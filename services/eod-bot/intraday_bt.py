"""Backtest the live strong-start entry on 15-min bars.

Per setup from the EOD screen (signal close t), on the next session d only (live: weak start ->
skipped):
  1. The 15-min opening-range candle must pass entries.strong_start: gap up within limits, green,
     closes above the previous close, first-candle RVOL >= 1.5 vs prior days' first candles.
  2. entry = OR high + 1 tick, stop = OR low (the 15-min candle low), target keeps the setup's R
     multiple (entries.retarget), as bot.py strongstart does.
  3. Filled when a later 15-min bar that day trades through entry (gap above -> that bar's open).
  4. Exits on 15-min bars for day d, then daily bars, MAX_HOLD sessions in all.
Modes: fixed = stop / target only; jump = also Dhan's trailing jump of 1R (stop steps up 1R for
each 1R of new high; UNVERIFIED vs Dhan's exact rule).

Conservative where bars hide the order: a bar that fills and touches the stop is a stop-out; stop
is checked before target; the trail moves only after a bar completes.
Usage: uv run python intraday_bt.py [--source dhan|yf]  (yf = Yahoo 15-min, last ~60 days only)
"""

import argparse
import datetime as dt
import math
import time
from collections.abc import Callable
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import backtest as bt
import core
import entries
import nse_eod
import numpy as np
import pandas as pd
import yaml

OR_MIN = 15
COST = 0.0025  # round trip, as regime_matrix
JUMP_R = 1.0  # bot.py order --trail-r default
MODES = ("fixed", "jump", "jump-hold", "low10-hold")  # *-hold: no target, no time stop
PRIOR_DAYS = 20  # calendar days of history before d (>= 10 sessions for first-candle RVOL)
VARIANTS: dict[str, entries.StrongStartParams] = {
    "live (SL <= 3% and 0.5x ADR)": {},
    "no SL cap": {"max_sl": 1.0, "adr_mult": 99.0},
}


def jump_stop(stop0: float, entry: float, risk: float, high: float) -> float:
    """Dhan trailing jump: stop rises one jump (JUMP_R x risk) per jump of price above entry."""
    step = JUMP_R * risk
    return stop0 + max(0, math.floor((high - entry) / step)) * step


def trade(px: float, ex: float, risk: float, d: int, i: int, why: str) -> dict[str, Any]:
    r = (ex - px) / risk - COST * px / risk
    return {"entry": px, "exit": ex, "r": r, "fill_i": d, "exit_i": i, "why": why, "open": False}


def simulate(
    day: pd.DataFrame,
    o: bt.FloatArray,
    h: bt.FloatArray,
    lo: bt.FloatArray,
    c: bt.FloatArray,
    d: int,
    entry: float,
    stop: float,
    target: float,
    mode: str = "fixed",
) -> dict[str, Any] | None:
    """day: day d's 15-min bars AFTER the opening-range bar. o/h/lo/c: daily bars, d = day d's
    index. None if entry never trades that day."""
    risk = entry - stop
    if risk <= 0:
        return None
    hold = mode.endswith("-hold")  # no target, no time stop: ride until the trail is hit
    if hold:
        target = math.inf
    jumps = mode in ("jump", "jump-hold")
    px: float | None = None
    cur = stop

    def exit_px(bo: float, bh: float, bl: float) -> float | None:
        if bo <= cur:
            return bo
        if bl <= cur:
            return cur
        if bo >= target:
            return bo
        if bh >= target:
            return target
        return None

    for bo, bh, bl in day[["open", "high", "low"]].itertuples(index=False):
        if px is None:
            if bh < entry:
                continue
            px = max(float(bo), entry)
            if bl <= cur:  # filled and touched the stop in one bar: assume the stop
                return trade(px, cur, risk, d, d, "stop on fill bar")
            if bh >= target:
                return trade(px, target, risk, d, d, "target")
        else:
            ex = exit_px(float(bo), float(bh), float(bl))
            if ex is not None:
                return trade(px, ex, risk, d, d, "exit day 1")
        if jumps:
            cur = max(cur, jump_stop(stop, entry, risk, float(bh)))
    if px is None:
        return None
    n = len(c)
    end = n if hold else min(d + bt.MAX_HOLD, n)
    for i in range(d + 1, end):
        ex = exit_px(float(o[i]), float(h[i]), float(lo[i]))
        if ex is not None:
            return trade(px, ex, risk, d, i, "exit")
        if jumps:
            cur = max(cur, jump_stop(stop, entry, risk, float(h[i])))
        if mode == "low10-hold" and c[i] >= entry + risk:
            cur = max(cur, float(lo[max(d + 1, i - bt.TRAIL_LOOKBACK + 1) : i + 1].min()))
    i = end - 1
    still_open = i == n - 1 and (hold or i < d + bt.MAX_HOLD - 1)
    tr = trade(px, float(c[i]), risk, d, i, "open" if still_open else "time")
    return {**tr, "open": still_open}


def setups_for(args: tuple[str, pd.DataFrame, list[dict[str, Any]], str]) -> list[dict[str, Any]]:
    """Every screener setup on one symbol since start (overlap rule applied per mode later)."""
    sym, df, screeners, start = args
    cand, dates = bt.candidates(df), df["date"].to_numpy(str)
    out: list[dict[str, Any]] = []
    for t in range(250, len(df) - 1):
        if not cand[t] or dates[t] < start:
            continue
        win = df.iloc[t - 250 : t + 1].reset_index(drop=True)
        for sc in screeners:
            s = core.screen_one(win, sc)
            if s:
                out.append({"symbol": sym, "screener": sc["name"], "signal": dates[t],
                            "day": dates[t + 1], "entry": s["entry"], "stop": s["stop"],
                            "target": s["target"]})  # fmt: skip
    return out


def store(con: nse_eod.Con, source: str, sym: str, day: str, bars: pd.DataFrame) -> None:
    """Cache bars in market.duckdb, keyed by source so vendors never mix."""
    df = bars[["date", "open", "high", "low", "close", "volume"]].astype({"date": str}).copy()
    df["date"] = [pd.Timestamp(d).isoformat() for d in df["date"]]
    df.insert(0, "symbol", sym)
    df.insert(0, "source", source)
    nse_eod.upsert(con, "bars15", df)
    con.execute("insert or ignore into got15 values(?,?,?)", [source, sym, day])


def with_retry(
    call: Callable[..., pd.DataFrame],
    *args: str,
    tries: int = 6,
    base: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> pd.DataFrame:
    """Retry Dhan rate-limit refusals (DH-904) with 1, 2, 4.. s back-off; other errors raise."""
    for n in range(tries):
        try:
            return call(*args)
        except RuntimeError as e:  # dhan_io.DhanError; remarks carry the DH-904 code
            if "DH-904" not in str(e) or n == tries - 1:
                raise
            sleep(base * 2**n)
    raise AssertionError("unreachable")


def fetch_dhan(setups: pd.DataFrame, con: nse_eod.Con) -> None:
    """15-min bars from PRIOR_DAYS before each setup day to its close; cached for reruns."""
    import dhan_io

    dh, _ = dhan_io.client()
    ids = dhan_io.instruments()
    todo = setups[["symbol", "day"]].drop_duplicates()
    have = set(con.execute("select symbol, day from got15 where source = 'dhan'").fetchall())

    def get(sid: str, start: str, end: str) -> pd.DataFrame:
        resp = dh.intraday_minute_data(sid, dhan_io.NSE_EQ, "EQUITY", start, end, interval=OR_MIN)
        return dhan_io.bars_from_response(resp)

    for k, (sym, day) in enumerate(todo.itertuples(index=False)):
        sym, day = str(sym), str(day)
        if (sym, day) in have or sym not in ids:
            continue
        d0 = (dt.date.fromisoformat(day) - dt.timedelta(days=PRIOR_DAYS)).isoformat()
        sid = ids[sym]["security_id"]
        try:
            bars = with_retry(
                get,
                sid,
                f"{d0} 09:00:00",  # fromDate is exclusive: 09:15 drops the first bar
                f"{day} 15:30:00",
            )
        except dhan_io.DhanError as e:  # one bad symbol must not abort the rest
            print(f"skip {sym} {day}: {e}")
            continue
        finally:
            time.sleep(dhan_io.HIST_SLEEP)
        store(con, "dhan", sym, day, bars)
        if k % 50 == 0:
            print(f"fetched {k}/{len(todo)}")


def fetch_yf(setups: pd.DataFrame, con: nse_eod.Con) -> None:
    """Yahoo 15-min bars, last ~60 days only: a smoke test of the pipeline, not a backtest."""
    import yfinance as yf

    for sym in sorted({str(s) for s in setups["symbol"]}):
        h = yf.Ticker(f"{sym}.NS").history(period="60d", interval=f"{OR_MIN}m", auto_adjust=False)
        if h.empty:
            continue
        bars = h.reset_index().rename(columns=str.lower).rename(columns={"datetime": "date"})
        bars["date"] = pd.to_datetime(bars["date"]).dt.tz_convert("Asia/Kolkata")
        for day in setups.loc[setups["symbol"] == sym, "day"]:
            keep = (bars["date"].dt.strftime("%Y-%m-%d") <= str(day)).to_numpy(bool)
            store(con, "yf", sym, str(day), bars.iloc[np.flatnonzero(keep)])


def load_bars(con: nse_eod.Con, source: str, sym: str, day: str) -> pd.DataFrame:
    d0 = (dt.date.fromisoformat(day) - dt.timedelta(days=PRIOR_DAYS)).isoformat()
    df = con.execute(
        "select date, open, high, low, close, volume from bars15 where source = ? and symbol = ?"
        " and date >= ? and date < ? order by date",
        [source, sym, d0, day + "T23"],
    ).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


GAP_PREFILTER = (-0.01, 0.04)  # loose vs strong_start's (0, 3%]: 15m prev close != NSE close


def gap_candidates(setups: pd.DataFrame, data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Setups whose day opened within GAP_PREFILTER of the prior daily close. strong_start needs
    a 0-3% gap at the open, so the rest cannot qualify; skipping them saves the 15m fetch."""
    gaps: dict[tuple[str, str], float] = {}
    for sym in setups["symbol"].unique():
        df = data[str(sym)]
        g = df["open"] / df["close"].shift(1) - 1
        gaps.update(zip(((str(sym), str(d)) for d in df["date"]), g.to_numpy(float), strict=True))
    lo, hi = GAP_PREFILTER
    keys = zip(setups["symbol"].astype(str), setups["day"].astype(str), strict=True)
    gap = np.array([gaps.get(k, np.nan) for k in keys])
    return setups[(gap > lo) & (gap <= hi)]


def same_scale(first_open: float, daily_open: float, tol: float = 0.02) -> bool:
    """Intraday and daily bars must be on one price scale before they are joined."""
    return abs(first_open / daily_open - 1) <= tol


def evaluate(
    setups: pd.DataFrame, data: dict[str, pd.DataFrame], con: nse_eod.Con, source: str
) -> pd.DataFrame:
    """One row per (variant, setup) that was weak, plus one per (variant, mode) when strong."""
    out: list[dict[str, Any]] = []
    for s in setups.to_dict("records"):
        sym, day = str(s["symbol"]), str(s["day"])
        bars = load_bars(con, source, sym, day)
        if bars.empty:
            continue
        on_day = (bars["date"].dt.strftime("%Y-%m-%d") == day).to_numpy(bool)
        if not on_day.any() or on_day.all():
            continue
        today = bars.iloc[np.flatnonzero(on_day)]
        prior = bars.iloc[np.flatnonzero(~on_day)]
        upto_or = pd.concat([prior, today.iloc[:1]])
        df = data[sym]
        d = int(np.flatnonzero(df["date"].to_numpy(str) == day)[0])
        o, h, lo, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        if not same_scale(float(today["open"].iloc[0]), o[d]):
            continue  # vendor bars adjusted for a later split/bonus; NSE daily bars are not
        for name, p in VARIANTS.items():
            sig = entries.strong_start(upto_or, adr=entries.daily_range(upto_or), **p)
            base: dict[str, Any] = {
                "variant": name,
                "symbol": sym,
                "screener": s["screener"],
                "signal": s["signal"],
                "day": day,
                "gap": sig.get("gap"),
                "rvol": sig.get("rvol"),
                "sl_pct": sig.get("sl_pct"),
            }
            if not sig["ok"]:
                out.append({**base, "mode": "-", "status": "weak", "reason": sig["reason"]})
                continue
            tgt = entries.retarget(
                sig["entry"], sig["stop"], float(s["entry"]), float(s["stop"]), float(s["target"])
            )
            for mode in MODES:
                tr = simulate(today.iloc[1:], o, h, lo, c, d, sig["entry"], sig["stop"], tgt, mode)
                st = "no fill" if tr is None else "traded"
                out.append({**base, "mode": mode, "status": st, **(tr or {})})
    return pd.DataFrame(out)


def no_overlap(res: pd.DataFrame) -> pd.DataFrame:
    """Live takes one position per symbol: drop trades that start before the previous exit."""
    t = res[res["status"] == "traded"].sort_values("day")
    keep: list[Any] = []
    for _, g in t.groupby(["variant", "mode", "symbol"]):
        last = -1
        for i, fill_i, exit_i in zip(g.index, g["fill_i"], g["exit_i"], strict=True):
            if fill_i > last:
                keep.append(i)
                last = int(exit_i)
    return t.loc[keep]


def main(argv: list[str] | None = None) -> None:
    import regime_matrix as rm

    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=["dhan", "yf"], default="dhan")
    p.add_argument("--years", type=float, default=3)
    p.add_argument("--screeners", default="all", help="comma list, or all long screeners")
    p.add_argument("--db", default=str(nse_eod.DB), help="DuckDB file (a copy if one is busy)")
    a = p.parse_args(argv)
    cfg = yaml.safe_load(Path("config.yaml").read_text())
    scs = [s for s in cfg["screeners"] if s.get("side", "long") == "long"
           and (a.screeners == "all" or s["name"] in a.screeners.split(","))]  # fmt: skip
    con_eod = nse_eod.connect(a.db)
    data = rm.stocks_only(nse_eod.load(con_eod, min_sessions=300), nse_eod.listings(con_eod))
    last = max(str(g["date"].iloc[-1]) for g in data.values())
    days = 85 if a.source == "yf" else int(365 * a.years)
    start = (pd.Timestamp(last) - pd.Timedelta(days=days)).date().isoformat()
    with get_context("spawn").Pool() as pool:  # fork deadlocks on duckdb's thread pool
        jobs = [(s, g, scs, start) for s, g in data.items()]
        rows = [r for ch in pool.imap_unordered(setups_for, jobs, 20) for r in ch]
    setups = pd.DataFrame(rows)
    print(f"{len(setups)} setups {start}..{last}")
    setups = gap_candidates(setups, data)
    print(f"{len(setups)} open within the gap prefilter {GAP_PREFILTER}")
    (fetch_yf if a.source == "yf" else fetch_dhan)(setups, con_eod)
    res = evaluate(setups, data, con_eod, a.source)
    res.to_csv("intraday_trades.csv", index=False)
    tr = no_overlap(res)
    pd.set_option("display.width", 200)
    print("\n== funnel: setups with bars -> strong start -> filled (fixed mode)")
    for v, g in res.groupby("variant"):
        n = g.drop_duplicates(["symbol", "day"])
        strong = int((n["status"] != "weak").sum())
        filled = int(((g["status"] == "traded") & (g["mode"] == "fixed")).sum())
        print(f"{v}: {len(n)} -> {strong} -> {filled}")
    w = res[(res["status"] == "weak") & res["variant"].str.startswith("live")]
    print("\n== first failed check (live)")
    print(w["reason"].str.split(";").str[0].str.replace(r"[-\d.%()\[\], ]+", " ", regex=True)
          .str.strip().value_counts().to_string())  # fmt: skip
    closed = tr[~tr["open"].astype(bool)]
    print("\n== closed trades (R net of 0.25% costs)")
    for (v, m), g in closed.groupby(["variant", "mode"]):
        r = g["r"]
        print(f"{v:30} {m:6} n {len(r):4}  mean {r.mean():+.2f}  total {r.sum():+.1f}  "
              f"win {100 * (r > 0).mean():.0f}%")  # fmt: skip


if __name__ == "__main__":
    main()
