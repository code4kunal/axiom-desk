"""Daily-bar backtest of our screeners: signal at close -> buy-stop entry next sessions -> stop / 3R
/ trail.

shortcut: daily bars only, so the Manas strong-start intraday entry is NOT simulated (entry =
buy-stop at the
screener's level); every trade is sized at 1R, no capital or overlap limits.

Usage: .venv311/bin/python backtest.py [--years 3] [--screeners tight_flag,bottom_flag]
"""

import argparse
import sqlite3
from collections.abc import Iterable
from multiprocessing import Pool
from pathlib import Path
from typing import Any, TypedDict, cast

import core
import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml

FloatArray = npt.NDArray[np.float64]
Screener = dict[str, Any]  # one entry of config.yaml's screeners list

ENTRY_WINDOW = 5  # sessions a pending buy-stop stays live
MAX_HOLD = 40  # sessions; then exit at close
TRAIL_LOOKBACK = 10  # trail: stop = lowest low of the last N sessions once +1R


MODES = ("3r", "trail", "be", "ema", "confirm")


class Trade(TypedDict):
    fill_i: int
    exit_i: int
    entry: float
    exit: float
    r: float
    open: bool


def confirm_fill(
    c: FloatArray, v: FloatArray, avg_v: FloatArray, t: int, entry: float
) -> int | None:
    """First session in the window that CLOSES above entry on >= 1.5x average volume
    (buy at that close)."""
    return next((i for i in range(t + 1, min(t + 1 + ENTRY_WINDOW, len(c)))
                 if c[i] >= entry and v[i] >= 1.5 * avg_v[i]), None)  # fmt: skip


def simulate(
    o: FloatArray,
    h: FloatArray,
    lo: FloatArray,
    c: FloatArray,
    t: int,
    entry: float,
    stop: float,
    target: float,
    mode: str = "3r",
    ema: FloatArray | None = None,
    close_fill: int | None = None,
) -> Trade | None:
    """Arrays oldest first; signal on bar t. Returns dict or None if never filled. Stop checked
    before target
    on the same bar (conservative); gaps fill at the open.
    Modes: 3r = fixed 3R target; trail = 10-day-low trail after +1R; be = 3R target, stop to
    breakeven after
    a close at +1R; ema = no target, exit at the close below the 10-EMA; confirm = 3R, filled at
    close_fill's close.
    """
    n = len(c)
    if close_fill is not None:  # bought at that session's close; exits start next session
        fill, px = close_fill, c[close_fill]
        stop = min(stop, px - (entry - stop))  # keep the planned risk below the real fill
        target = px + 3 * (px - stop)
    else:
        fill = next((i for i in range(t + 1, min(t + 1 + ENTRY_WINDOW, n)) if h[i] >= entry), None)
        if fill is None:
            return None
        px = max(o[fill], entry)
    risk = (px if close_fill is not None else entry) - stop
    if risk <= 0:  # entry at/below stop; also implies the fill is above the stop
        return None
    cur_stop, exit_px, exit_i = stop, None, -1  # exit_i is only read once exit_px is set
    first = fill + 1 if close_fill is not None else fill
    has_target = mode in ("3r", "be", "confirm")
    for i in range(first, min(fill + MAX_HOLD, n)):
        if i > fill and o[i] <= cur_stop:
            exit_px, exit_i = o[i], i
        elif lo[i] <= cur_stop:
            exit_px, exit_i = cur_stop, i
        elif has_target and i > fill and o[i] >= target:
            exit_px, exit_i = o[i], i
        elif has_target and h[i] >= target:
            exit_px, exit_i = target, i
        elif mode == "ema" and i > fill:
            if ema is None:  # same crash point as the old `ema[i]` on None
                raise TypeError("mode='ema' needs ema")
            if c[i] < ema[i]:
                exit_px, exit_i = c[i], i
        if exit_px is not None:
            break
        if mode == "be" and c[i] >= px + risk:
            cur_stop = max(cur_stop, px)
        if mode == "trail" and c[i] >= entry + risk:
            cur_stop = max(cur_stop, lo[max(fill, i - TRAIL_LOOKBACK + 1) : i + 1].min())
    still_open = False
    if exit_px is None:  # time stop, or data ended (open trade marked at last close)
        exit_i = min(fill + MAX_HOLD, n) - 1
        exit_px = c[exit_i]
        still_open = exit_i == n - 1 and exit_i < fill + MAX_HOLD - 1
    # R = planned risk (position sized at plan)
    return {"fill_i": fill, "exit_i": exit_i, "entry": px, "exit": exit_px,
            "r": (exit_px - px) / risk,
            "open": still_open}  # fmt: skip


def candidates(df: pd.DataFrame) -> npt.NDArray[np.bool_]:
    """Cheap vectorised pre-filter: liquid, and a 20%+ move into a recent high
    (both patterns need one)."""
    hi31 = df["high"].rolling(31).max()
    lo60 = df["low"].rolling(60).min()
    turnover = (df["close"] * df["volume"]).rolling(20).mean()
    return ((turnover >= 1e8) & (hi31 >= 1.2 * lo60) & (df["close"] >= 0.75 * hi31)).to_numpy()


FEATURES = ("ret_63", "adr_20", "rvol", "rsi_14", "atr_ext_50", "move_pct", "flag_depth",
            "tight_5", "flag_vol_ratio", "dryup_vol_ratio", "breakout_vol_x", "base_depth",
            "thrust_pct", "give_back")  # fmt: skip


def scan_symbol(
    args: tuple[str, pd.DataFrame, list[Screener], str, FloatArray],
) -> list[dict[str, Any]]:
    sym, df, screeners, start_date, rs = args
    o, h, lo, c, v = (df[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    ema = df["close"].ewm(span=10, adjust=False).mean().to_numpy()
    avg_v = df["volume"].shift(1).rolling(50).mean().to_numpy()
    cand, dates = candidates(df), df["date"].to_numpy()
    out: list[dict[str, Any]] = []
    for sc in screeners:
        busy = dict.fromkeys(
            MODES, -1
        )  # no new trade on a symbol while one is live (per exit mode)
        for t in range(len(df) - 1):
            if t <= min(busy.values()) or not cand[t] or dates[t] < start_date or t < 250:
                continue
            win = df.iloc[t - 250 : t + 1].reset_index(drop=True)
            setup = core.screen_one(win, sc)
            if not setup:
                continue
            ns = core.namespace(win, sc)
            feats = {k: float(ns[k]) for k in FEATURES if k in ns}
            for mode in MODES:
                if t <= busy[mode]:
                    continue
                cf: int | None = None
                if mode == "confirm":
                    cf = confirm_fill(c, v, avg_v, t, setup["entry"])
                    tr = None if cf is None else simulate(o, h, lo, c, t, setup["entry"],
                                                          setup["stop"], setup["target"], mode,
                                                          close_fill=cf)  # fmt: skip
                else:
                    tr = simulate(
                        o,
                        h,
                        lo,
                        c,
                        t,
                        setup["entry"],
                        setup["stop"],
                        setup["target"],
                        mode,
                        ema=ema,
                    )
                busy[mode] = tr["exit_i"] if tr else t + ENTRY_WINDOW
                if tr:
                    f = tr["fill_i"]
                    out.append({"symbol": sym, "screener": sc["name"], "mode": mode,
                                "signal": dates[t], "fill": dates[f],
                                "exit_date": dates[tr["exit_i"]], "hold": tr["exit_i"] - f,
                                "sl_pct": 1 - setup["stop"] / setup["entry"], "rs_rank": rs[t],
                                "fill_clv": (c[f] - lo[f]) / (h[f] - lo[f])
                                if h[f] > lo[f] else 0.5,
                                "fill_vol_x": v[f] / avg_v[f],
                                "gap_fill": tr["entry"] / setup["entry"] - 1,
                                **feats,
                                **{k: tr[k] for k in ("entry", "exit", "r", "open")}})  # fmt: skip
    return out


def summarize(tr: pd.DataFrame) -> pd.DataFrame:
    def stats(g: pd.DataFrame) -> "pd.Series[float]":
        r = g["r"].to_numpy()
        eq = np.cumsum(r[np.argsort(g["fill"].to_numpy(), kind="stable")])
        return pd.Series({
            "trades": len(r), "win%": 100 * (r > 0).mean(),
            "avg_win_R": r[r > 0].mean() if (r > 0).any() else 0,
            "avg_loss_R": r[r <= 0].mean() if (r <= 0).any() else 0,
            "expectancy_R": r.mean(), "total_R": r.sum(),
            "max_dd_R": (np.maximum.accumulate(eq) - eq).max() if len(eq) else 0,
            "avg_hold": g["hold"].mean(),
        })  # fmt: skip

    # pandas 3 (pinned 3.1.1) already excludes group keys; stubs lack include_groups.
    # cast: stubs type a Series-returning apply as Series | DataFrame; per-group Series -> DataFrame
    return cast(pd.DataFrame, tr.groupby(["screener", "mode"]).apply(stats))


def regime_features(con: sqlite3.Connection, dates: Iterable[str]) -> pd.DataFrame:
    """What our regime model showed at each signal date's close: score, exposure, breadth,
    extension."""
    import nse_eod
    import regime

    data = nse_eod.load(con, min_sessions=60)
    close = pd.DataFrame({s: g.set_index("date")["close"] for s, g in data.items()}).sort_index()
    br = regime.breadth(close)
    ix, vix = nse_eod.load_index(con), nse_eod.load_index(con, "India VIX")
    ext = core.add_indicators(ix).set_index("date")
    rows: dict[str, dict[str, float]] = {}
    for d in sorted(set(dates)):
        i = ix[ix["date"] <= d]
        b, v = br[br.index <= d], vix[vix["date"] <= d]
        if len(i) > 60 and len(b) > 70 and len(v) > 6:
            a = regime.assess(i, b, v)
            last: str = i["date"].iloc[-1]
            e = ext.loc[last]
            rows[d] = {"score": a["score"], "exposure": a["exposure"], "t2108": a["t2108"],
                       "ratio10": a["ratio10"],
                       "t2108_5d": b["t2108"].iloc[-1] - b["t2108"].iloc[-6],
                       "nifty_ext50": e["close"] / e["sma_50"] - 1}  # fmt: skip
    return pd.DataFrame.from_dict(rows, orient="index")


def main(argv: list[str] | None = None) -> None:
    import nse_eod

    p = argparse.ArgumentParser()
    p.add_argument("--years", type=float, default=3)
    p.add_argument("--screeners", default="tight_flag,bottom_flag,qm_breakout")
    a = p.parse_args(argv)
    cfg = yaml.safe_load(Path("config.yaml").read_text())
    scs = [s for s in cfg["screeners"] if s["name"] in a.screeners.split(",")]
    con = nse_eod.connect()
    data = nse_eod.load(con, min_sessions=300)
    last = max(g["date"].iloc[-1] for g in data.values())
    start = (pd.Timestamp(last) - pd.DateOffset(years=a.years)).date().isoformat()
    close = pd.DataFrame({s: g.set_index("date")["close"] for s, g in data.items()}).sort_index()
    rs = (close / close.shift(63) - 1).rank(
        axis=1, pct=True
    )  # 3-month return percentile vs all stocks
    jobs = [(s, g, scs, start, rs[s].reindex(g["date"]).to_numpy()) for s, g in data.items()]
    with Pool() as pool:
        rows = [r for chunk in pool.imap_unordered(scan_symbol, jobs, 20) for r in chunk]
    tr = pd.DataFrame(rows)
    if tr.empty:
        print("no trades")
        return
    tr = tr.join(regime_features(con, tr["signal"]), on="signal")
    tr.to_csv("backtest_trades.csv", index=False)
    pd.set_option("display.width", 200)
    print(f"{len(data)} symbols, signals from {start} to {last}")
    print("\n== ALL SIGNALS\n", summarize(tr).round(2).to_string())
    f = tr[tr["exposure"] > 0]
    print(
        "\n== REGIME FILTER (skip signals when exposure = 0)\n",
        summarize(f).round(2).to_string(),
    )
    w = f.assign(r=f["r"] * f["exposure"])
    print("\n== REGIME-SIZED (R x exposure)\n", summarize(w).round(2).to_string())
    tr["year"] = tr["fill"].str[:4]
    print("\n== BY YEAR (trail mode, total R)\n",
          tr[tr["mode"] == "trail"]
          .pivot_table(index="screener", columns="year", values="r", aggfunc="sum")
          .round(1).to_string())  # fmt: skip
    best = tr[tr["mode"] == "trail"].nlargest(10, "r")[
        ["symbol", "screener", "fill", "exit_date", "entry", "exit", "r"]
    ]
    print("\n== BEST 10 (trail)\n", best.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
