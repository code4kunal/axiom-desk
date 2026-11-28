"""Strategy x regime matrix: which strategy (or cash) pays in which market regime.

Pre-registered rule, fixed before looking at the test half: a (strategy, regime) cell is ON when
its TRAIN mean is > 0 with >= MIN_N observations (trades; months for rotation). The playbook trades
only ON cells and is judged on TEST only, against running the strategy always.

Units: trade strategies in R net of costs; rotation in % per month net of costs (vs cash = 0).
Regime = backtest.regime_features exposure at the signal close (score ladder 0 / .25 / .6 / 1).

shortcut: 3 years of signals (250-session warmup on 1,000 stored), split-suspect stocks dropped;
re-run once more history is loaded.
Usage: uv run python regime_matrix.py  (needs backtest_trades.csv from `backtest.py --years 4`)
"""

import itertools
import re
from typing import Any

import backtest as bt
import core
import learn
import numpy as np
import pandas as pd

COST = 0.0025  # round trip: STT 0.1% a side on delivery + brokerage/slippage
SPLIT = "2025-05-01"  # signals before = train, on/after = test
MIN_N = {"rotation": 6}  # months; trade strategies default to 30 trades
MIN_TRADES = 30
BUCKET = {0.0: "0 risk-off", 0.25: "1 weak", 0.6: "2 ok", 1.0: "3 strong"}
MR_RSI, MR_HOLD, MR_STOP_ATR, MR_UNIV = 10.0, 10, 2.0, 150  # Connors RSI(2) in liquid names
# delisted ETFs are on neither NSE list; only then does the name decide (keeps GOLDIAM etc.)
FUND_LIKE = re.compile(r"ETF|BEES|LIQUID|GOLD|SILV|NIFTY|SENSEX|GILT|BOND")
ROT_N, ROT_UNIV = 20, 300  # momentum rotation: top 20 of the 300 most traded


def rsi(c: "pd.Series[float]", n: int = 2) -> "pd.Series[float]":
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def mr_simulate(
    o: bt.FloatArray,
    lo: bt.FloatArray,
    c: bt.FloatArray,
    sma5: bt.FloatArray,
    t: int,
    atr: float,
) -> dict[str, Any] | None:
    """Signal at t's close; buy t+1 open; exit first close above the 5-SMA, a 2-ATR stop, or
    MR_HOLD sessions."""
    n, fill = len(c), t + 1
    risk = MR_STOP_ATR * atr
    if fill >= n or not risk > 0:
        return None
    px = o[fill]
    stop = px - risk
    for i in range(fill, min(fill + MR_HOLD, n)):
        if i > fill and o[i] <= stop:
            ex = o[i]
        elif lo[i] <= stop:
            ex = stop
        elif c[i] > sma5[i]:
            ex = c[i]
        else:
            continue
        return {"fill_i": fill, "exit_i": i, "entry": px, "r": (ex - px) / risk, "open": False}
    i = min(fill + MR_HOLD, n) - 1
    still_open = i == n - 1 and i < fill + MR_HOLD - 1
    return {"fill_i": fill, "exit_i": i, "entry": px, "r": (c[i] - px) / risk, "open": still_open}


def mr_trades(
    df: pd.DataFrame, liquid: "np.ndarray[Any, np.dtype[np.bool_]]"
) -> list[dict[str, Any]]:
    close = df["close"]
    o, lo, c = (df[k].to_numpy(float) for k in ("open", "low", "close"))
    sma5 = close.rolling(5).mean().to_numpy(float)
    atr = core.add_indicators(df)["atr_14"].to_numpy(float)
    sig = ((close > close.rolling(200).mean()) & (rsi(close) < MR_RSI)).to_numpy(bool) & liquid
    dates, busy = df["date"].to_numpy(str), -1
    out: list[dict[str, Any]] = []
    for t in np.flatnonzero(sig):
        if t <= busy:
            continue
        tr = mr_simulate(o, lo, c, sma5, int(t), float(atr[t]))
        if tr is None:
            continue
        busy = tr["exit_i"]
        cost_r = COST * tr["entry"] / (MR_STOP_ATR * atr[t])
        out.append({"strategy": "mean_rev", "signal": dates[t], "r": tr["r"] - cost_r,
                    "open": tr["open"]})  # fmt: skip
    return out


def month_ends(dates: "pd.Index[str]") -> list[int]:
    """Index of each month's last session."""
    m = pd.Series(dates.str[:7])
    return [int(i) for i in np.flatnonzero((m != m.shift(-1)).to_numpy(bool))]


def momentum_z(close: pd.DataFrame) -> list[pd.DataFrame]:
    """Risk-adjusted 6m and 12m return panels (return / period volatility)."""
    daily = close.pct_change(fill_method=None)
    return [
        (close / close.shift(k) - 1) / (daily.rolling(k).std() * np.sqrt(k)) for k in (126, 252)
    ]


def rot_picks(
    z: list[pd.DataFrame], turnover: pd.DataFrame, t: int
) -> tuple[set[str], "pd.Index[str]"] | None:
    """Top ROT_N by summed cross-sectional z of the two momentum panels, among the ROT_UNIV most
    traded at session t. None if too few names have both lookbacks."""
    univ = turnover.iloc[t].nlargest(ROT_UNIV).index
    scores = [(s.iloc[t][univ] - s.iloc[t][univ].mean()) / s.iloc[t][univ].std() for s in z]
    score = (scores[0] + scores[1]).dropna()
    if len(score) < ROT_N:
        return None
    return set(score.nlargest(ROT_N).index.astype(str)), univ.astype(str)


def rotation(
    close: pd.DataFrame, open_: pd.DataFrame, turnover: pd.DataFrame
) -> list[dict[str, Any]]:
    """Each month-end close: rot_picks; buy next open, sell the open after the next month-end.
    Return net of turnover cost."""
    z, last = momentum_z(close), close.ffill()
    ends, prev = month_ends(close.index), set[str]()
    out: list[dict[str, Any]] = []
    for t, t2 in itertools.pairwise(ends):
        if t2 + 1 >= len(close):
            break
        got = rot_picks(z, turnover, t)
        if got is None:
            continue
        picks, univ = got
        buy = open_.iloc[t + 1]
        sell = open_.iloc[t2 + 1].fillna(last.iloc[t2])  # delisted/halted: last close
        rr = sell / buy - 1
        changed = len(picks - prev) / ROT_N
        out.append({"strategy": "rotation", "signal": str(close.index[t]),
                    "r": 100 * (rr[list(picks)].mean() - COST * changed),
                    "bench": 100 * rr[univ].mean(), "open": False})  # fmt: skip
        prev = picks
    return out


def stats(r: "pd.Series[float]") -> dict[str, float]:
    a = r.to_numpy(float)
    n = len(a)
    if n == 0:
        return {"n": 0, "mean": np.nan, "t": np.nan, "win%": np.nan, "total": 0.0, "max_dd": 0.0}
    eq = np.cumsum(a)
    sd = float(a.std(ddof=1)) if n > 1 else 0.0
    mean = float(a.mean())
    return {"n": n, "mean": mean, "t": mean / sd * float(np.sqrt(n)) if sd > 0 else np.nan,
            "win%": 100 * float((a > 0).mean()), "total": float(a.sum()),
            "max_dd": float((np.maximum.accumulate(eq) - eq).max())}  # fmt: skip


def matrix(obs: pd.DataFrame) -> pd.DataFrame:
    """obs: strategy, signal, r, exposure. One row per (strategy, regime, half)."""
    o = obs.assign(regime=obs["exposure"].map(BUCKET),
                   half=np.where(obs["signal"] < SPLIT, "train", "test"))  # fmt: skip
    rows = [{"strategy": s, "regime": g, "half": h, **stats(x["r"])}
            for (s, g, h), x in o.groupby(["strategy", "regime", "half"])]  # fmt: skip
    return pd.DataFrame(rows)


def playbook(m: pd.DataFrame) -> set[tuple[str, str]]:
    """Pre-registered: ON where the train mean > 0 on at least MIN_N observations."""
    tr = m[m["half"] == "train"]
    need = tr["strategy"].map(lambda s: MIN_N.get(str(s), MIN_TRADES))
    on = tr[(tr["n"] >= need) & (tr["mean"] > 0)]
    return {(str(s), str(g)) for s, g in zip(on["strategy"], on["regime"], strict=True)}


def judge(obs: pd.DataFrame, on: set[tuple[str, str]]) -> pd.DataFrame:
    """TEST half only: each strategy always-on vs only in its ON regimes (cash otherwise)."""
    t = obs[obs["signal"] >= SPLIT].assign(regime=lambda d: d["exposure"].map(BUCKET))
    rows: list[dict[str, Any]] = []
    for s, x in t.groupby("strategy"):
        keep = [(str(s), str(g)) in on for g in x["regime"]]
        rows.append({"strategy": s, "run": "always", **stats(x["r"])})
        rows.append({"strategy": s, "run": "playbook", **stats(x[keep]["r"])})
    return pd.DataFrame(rows)


def is_fund(sym: str, equities: set[str], etfs: set[str]) -> bool:
    """ETFs, liquid/gold funds and rights entitlements: not stocks, never in the universe."""
    if sym in etfs or re.search(r"-RE\d*$", sym):
        return True
    return sym not in equities and bool(FUND_LIKE.search(sym))


def stocks_only(
    data: dict[str, pd.DataFrame], lists: dict[str, set[str]]
) -> dict[str, pd.DataFrame]:
    return {s: g for s, g in data.items() if not is_fund(s, lists["equity"], lists["etf"])}


def panels(data: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """date x symbol close, open and 20-session average turnover."""
    close = pd.DataFrame({s: g.set_index("date")["close"] for s, g in data.items()}).sort_index()
    wide = {
        k: pd.DataFrame({s: g.set_index("date")[k] for s, g in data.items()}).reindex(close.index)
        for k in ("open", "volume")
    }
    return close, wide["open"], (close * wide["volume"]).rolling(20, min_periods=20).mean()


def main() -> None:
    import nse_eod

    con = nse_eod.connect()
    data = stocks_only(nse_eod.load(con, min_sessions=300), nse_eod.listings(con))
    close, open_, turnover = panels(data)
    liquid = turnover.rank(axis=1, ascending=False) <= MR_UNIV
    start = close.index[250]
    mr: list[dict[str, Any]] = []
    for s, g in data.items():
        mr += mr_trades(g, liquid[s].reindex(g["date"]).fillna(False).to_numpy(bool))
    rot = rotation(close, open_, turnover)
    trades = pd.read_csv("backtest_trades.csv")
    trades = trades[trades["mode"] == "confirm"]
    brk = pd.DataFrame({
        "strategy": np.where(trades["screener"] == "bottom_flag", "bottom_flag", "breakout"),
        "signal": trades["signal"], "r": learn.net_r(trades),
        "open": trades["open"]})  # fmt: skip
    obs: pd.DataFrame = pd.concat([brk, pd.DataFrame(mr), pd.DataFrame(rot)], ignore_index=True)
    obs = obs[obs["open"].eq(False) & obs["signal"].ge(start)]
    reg = bt.regime_features(con, [str(d) for d in obs["signal"].unique()])
    obs = obs.join(reg[["exposure"]], on="signal").dropna(subset=["exposure"])
    obs.to_csv("regime_matrix_obs.csv", index=False)
    m = matrix(obs)
    on = playbook(m)
    pd.set_option("display.width", 200)
    print(f"signals {obs['signal'].min()} .. {obs['signal'].max()}, split {SPLIT}, cost {COST:.2%}")
    print("units: R per trade (breakout, bottom_flag, mean_rev); % per month (rotation)\n")
    piv = m.pivot_table(index=["strategy", "regime"], columns="half", values=["n", "mean", "t"])
    print(piv.round(2).to_string())
    print("\nON cells (train mean > 0, enough n):", sorted(on) or "none")
    print("\n== TEST half: always-on vs playbook\n", judge(obs, on).round(2).to_string(index=False))
    if rot:
        r = pd.DataFrame(rot)
        print(f"\nrotation vs equal-weight universe: {r['r'].mean():+.2f}% vs "
              f"{r['bench'].mean():+.2f}% a month over {len(r)} months")  # fmt: skip


if __name__ == "__main__":
    main()
