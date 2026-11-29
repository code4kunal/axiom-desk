"""Walk-forward rule learner: every quarter, re-pick the entry/exit rule from the trailing year.

Honest by construction: a quarter is scored only with the rule chosen from data that ended
before it. Score = lower confidence bound of mean R (mean - std/sqrt(n)), so thin samples lose;
if no rule's bound is > 0 the learner sits in cash. Run monthly on new data = self-learning.
"""

import argparse
import itertools
import json
from collections.abc import Iterable
from pathlib import Path
from typing import TypedDict

import pandas as pd

COST = 0.0025  # round trip, fraction of entry
LOOKBACK_DAYS = 365
MIN_TRADES = 20
PLAYBOOK = Path("playbook.json")


class Rule(TypedDict):
    mode: str
    rs_min: float
    exposure_min: float
    screener: str


def rules(trades: pd.DataFrame) -> list[Rule]:
    """Pre-registered grid; modes and screeners enumerated from the data."""
    modes = sorted(trades["mode"].unique())
    scs = ["all", *sorted(trades["screener"].unique())]
    grid = itertools.product(modes, (0.0, 0.8, 0.9), (0.0, 0.6), scs)
    return [Rule(mode=m, rs_min=r, exposure_min=e, screener=s) for m, r, e, s in grid]


def risk_frac(trades: pd.DataFrame) -> pd.Series:
    """Fraction of the position lost at -1R. shortcut: trade files written before risk_pct
    existed fall back to the planned sl_pct, which understates confirm-mode risk; rerun."""
    return trades["risk_pct"] if "risk_pct" in trades else trades["sl_pct"]


def net_r(trades: pd.DataFrame) -> pd.Series:
    return trades["r"] - COST / risk_frac(trades)


def select(trades: pd.DataFrame, rule: Rule) -> pd.DataFrame:
    m = (trades["mode"].eq(rule["mode"]) & trades["rs_rank"].ge(rule["rs_min"])
         & trades["exposure"].ge(rule["exposure_min"]))  # fmt: skip
    if rule["screener"] != "all":
        m &= trades["screener"].eq(rule["screener"])
    return trades[m]


def score(r: pd.Series) -> float:
    """Lower 1-sigma bound of mean R; -inf below MIN_TRADES."""
    if len(r) < MIN_TRADES:
        return float("-inf")
    return float(r.mean() - r.std(ddof=1) / len(r) ** 0.5)


def best(trades: pd.DataFrame, grid: Iterable[Rule]) -> tuple[Rule | None, float]:
    top: tuple[Rule | None, float] = (None, 0.0)  # must beat 0 or stay in cash
    for rule in grid:
        s = score(select(trades, rule)["net_r"])
        if s > top[1]:
            top = (rule, s)
    return top


def walk_forward(trades: pd.DataFrame, start: str, step: str = "QS") -> pd.DataFrame:
    """One row per out-of-sample trade, tagged with the quarter and the rule picked for it."""
    t = trades[~trades["open"].astype(bool)].assign(net_r=net_r)
    t = t.assign(sig=pd.to_datetime(t["signal"]))
    grid = rules(t)
    out: list[pd.DataFrame] = []
    edges = pd.date_range(start, t["sig"].max() + pd.DateOffset(months=3), freq=step)
    for a, b in itertools.pairwise(edges):
        # train on trades that had CLOSED before the quarter starts: no peeking at exits
        done = pd.to_datetime(t["exit_date"]) < a
        train = t[(t["sig"] >= a - pd.Timedelta(days=LOOKBACK_DAYS)) & done]
        rule, s = best(train, grid)
        if rule is None:
            out.append(pd.DataFrame({"quarter": [a.date().isoformat()], "rule": ["cash"]}))
            continue
        test = select(t[(t["sig"] >= a) & (t["sig"] < b)], rule)
        if test.empty:  # keep the quarter in the log
            test = pd.DataFrame({"net_r": [float("nan")]})
        out.append(test.assign(quarter=a.date().isoformat(), rule=json.dumps(rule), train_lcb=s))
    return pd.concat(out, ignore_index=True)


def static(trades: pd.DataFrame, rule: Rule, start: str) -> pd.Series:
    t = trades[~trades["open"].astype(bool)].assign(net_r=net_r)
    return select(t[t["signal"] >= start], rule)["net_r"]


class Book(TypedDict):
    equity: float
    trades: int
    skipped: int
    max_dd: float
    curve: list[tuple[str, float]]  # (exit date, equity after that day's realised P&L)


def portfolio(trades: pd.DataFrame, risk: float = 0.01, slots: int = 5) -> Book:
    """Trades in fill order: each risks `risk` of equity at entry (position <= 1/slots of
    equity); at most `slots` open and one per symbol; extra signals are skipped, not queued.
    P&L is realised on exit_date, so sizing never sees a future result.
    shortcut: open positions are not marked to market, so max_dd is a lower bound."""
    eq, peak, dd, taken, skipped = 1.0, 1.0, 0.0, 0, 0
    live: list[tuple[str, str, float]] = []  # (exit_date, symbol, P&L in equity units)
    curve: list[tuple[str, float]] = []

    def realise(upto: str) -> None:
        nonlocal eq, peak, dd
        for day, _, pnl in sorted(x for x in live if x[0] <= upto):
            eq += pnl
            peak = max(peak, eq)
            dd = max(dd, 1 - eq / peak)
            if curve and curve[-1][0] == day:
                curve[-1] = (day, eq)
            else:
                curve.append((day, eq))
        live[:] = [x for x in live if x[0] > upto]

    rows = trades.assign(_risk=risk_frac(trades)).sort_values(["fill", "symbol"])
    for x in rows.to_dict("records"):
        realise(x["fill"])
        if len(live) >= slots or any(s == x["symbol"] for _, s, _ in live):
            skipped += 1
            continue
        size = min(risk / x["_risk"], 1 / slots)
        live.append((x["exit_date"], x["symbol"], eq * size * x["_risk"] * x["net_r"]))
        taken += 1
    realise("9999-12-31")
    return Book(equity=eq, trades=taken, skipped=skipped, max_dd=dd, curve=curve)


def cagr(equity: float, start: str, end: str) -> float:
    yrs = (pd.Timestamp(end) - pd.Timestamp(start)).days / 365.25
    return equity ** (1 / yrs) - 1


def summary(r: pd.Series) -> str:
    r = r.dropna()
    if r.empty:
        return "n    0"
    win = 100 * (r > 0).mean()
    return f"n {len(r):4}  mean {r.mean():+.2f}R  total {r.sum():+6.1f}R  win {win:.0f}%"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--trades", default="backtest_trades.csv")
    p.add_argument("--start", default="2024-10-01", help="first out-of-sample quarter")
    a = p.parse_args(argv)
    trades = pd.read_csv(a.trades)
    wf = walk_forward(trades, a.start)
    print("== learning log: rule chosen each quarter (from the trailing year only)")
    for q, g in wf.groupby("quarter", sort=True):
        print(f"{q}  {g['rule'].iloc[0]:90}  {summary(g['net_r']) if 'net_r' in g else 'n    0'}")
    print("\n== out of sample, same period")
    print(f"{'walk-forward learner':28} {summary(wf.get('net_r', pd.Series(dtype=float)))}")
    base = Rule(mode="3r", rs_min=0.9, exposure_min=0.0, screener="all")
    print(f"{'static RS>=90 + 3R':28} {summary(static(trades, base, a.start))}")
    t = trades[~trades["open"].astype(bool)].assign(net_r=net_r)
    t = t[t["signal"].ge(a.start)]
    hind, _ = best(t, rules(t))
    if hind is not None:
        label = "hindsight best (cheating)"
        print(f"{label:28} {summary(select(t, hind)['net_r'])}  {json.dumps(hind)}")
    print("\n== CAGR, risk 1%/trade (open trades marked at last close; split at 2025-05-01)")
    full = trades.assign(net_r=net_r)
    lo, hi, mid = str(full["fill"].min()), str(full["exit_date"].max()), "2025-05-01"
    named = {
        "RS>=90 + 3R": Rule(mode="3r", rs_min=0.9, exposure_min=0.0, screener="all"),
        "RS>=90 + 3R risk-on": Rule(mode="3r", rs_min=0.9, exposure_min=0.6, screener="all"),
        "RS>=90 + trail 40d": Rule(mode="trail", rs_min=0.9, exposure_min=0.0, screener="all"),
        "RS>=90 + trail 1y": Rule(mode="trail_long", rs_min=0.9, exposure_min=0.0, screener="all"),
        "all + 3R": Rule(mode="3r", rs_min=0.0, exposure_min=0.0, screener="all"),
    }
    for name, rule in named.items():
        g = select(full, rule)
        for slots in (5, 10):
            cells: list[str] = []
            for a0, b0, part in ((lo, hi, g), (lo, mid, g[g["signal"] < mid]),
                                 (mid, hi, g[g["signal"] >= mid])):  # fmt: skip
                bk = portfolio(part, slots=slots)
                cells.append(f"{100 * cagr(bk['equity'], a0, b0):+6.1f}%")
            bk = portfolio(g, slots=slots)
            print(f"{name:22} slots {slots:2}  CAGR full {cells[0]} train {cells[1]} "
                  f"test {cells[2]}  trades {bk['trades']:3} skipped {bk['skipped']:3} "
                  f"maxDD {100 * bk['max_dd']:4.1f}%")  # fmt: skip
    # the live rule: chosen from the most recent closed year
    t_all = trades[~trades["open"].astype(bool)].assign(net_r=net_r)
    recent = t_all[
        pd.to_datetime(t_all["signal"]) >= pd.Timestamp.now() - pd.Timedelta(days=LOOKBACK_DAYS)
    ]
    live, s = best(recent, rules(t_all))
    PLAYBOOK.write_text(
        json.dumps({"rule": live, "train_lcb": s, "asof": str(pd.Timestamp.now().date())})
    )
    print(f"\nplaybook.json (next quarter's rule): {json.dumps(live)}  lcb {s:+.2f}R")


if __name__ == "__main__":
    main()
