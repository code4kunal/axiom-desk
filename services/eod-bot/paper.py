"""Paper trading of the backtested rules on EOD data.

Confirmed-close entry -> stop / 3R / 40-session exit. Each run replays every recent setup through
backtest.simulate on stored daily bars, so paper follows the exact backtest rules (no separate
live logic to drift). Run after `bot.py screen` has stored today's candles.
"""

import sqlite3
from typing import Any, Literal, Protocol, cast

import backtest as bt
import pandas as pd

SCREENERS = ("tight_flag", "bottom_flag", "qm_breakout")  # the ones with a tested paper rule
LOOKBACK_DAYS = 120  # setups older than this are settled and stay in the table


class _SqliteWritable(Protocol):
    def to_sql(
        self,
        name: str,
        con: sqlite3.Connection,
        *,
        if_exists: Literal["fail", "replace", "append"],
        index: bool,
    ) -> int | None: ...


def paper_status(
    df: pd.DataFrame, signal_date: str, entry: float, stop: float, target: float
) -> dict[str, Any]:
    """Status of a setup signalled at signal_date's close. df: one symbol's bars, oldest first."""
    dates = df["date"].to_numpy()
    idx = [i for i, d in enumerate(dates) if d <= signal_date]
    if not idx:
        return {"status": "no_data"}
    t = idx[-1]
    c, v = df["close"].to_numpy(float), df["volume"].to_numpy(float)
    avg_v = df["volume"].shift(1).rolling(50).mean().to_numpy()
    cf = bt.confirm_fill(c, v, avg_v, t, entry)
    if cf is None:
        waited = len(dates) - 1 - t
        return {"status": "expired" if waited >= bt.ENTRY_WINDOW else "pending", "waited": waited}
    o, h, lo = (df[k].to_numpy(float) for k in ("open", "high", "low"))
    tr = bt.simulate(o, h, lo, c, t, entry, stop, target, "confirm", close_fill=cf)
    if tr is None:  # entry <= stop; the old code crashed on tr["open"] here too
        raise TypeError("simulate returned no trade for a confirmed fill")
    done = not tr["open"]
    return {
        "status": "closed" if done else "open",
        "fill_date": dates[tr["fill_i"]],
        "entry": tr["entry"],
        "exit_date": dates[tr["exit_i"]] if done else None,
        "exit": tr["exit"] if done else None,
        "last": float(c[-1]),
        "r": tr["r"],
    }


def run(eod_con: sqlite3.Connection, wl_con: sqlite3.Connection, today: str) -> pd.DataFrame:
    """Replay recent setups from the watchlist; store and return their paper status."""
    import nse_eod

    since = (pd.Timestamp(today) - pd.Timedelta(days=LOOKBACK_DAYS)).date().isoformat()
    marks = ",".join("?" * len(SCREENERS))
    rows = wl_con.execute(
        "select id, for_date, symbol, screener, entry, stop, target from setups"
        " where market = 'NSE'"
        f" and side = 'long' and for_date >= ? and screener in ({marks})",
        (since, *SCREENERS),
    ).fetchall()
    data = nse_eod.load(eod_con, min_sessions=60)
    out: list[dict[str, Any]] = []
    for sid, for_date, sym, sc, entry, stop, target in rows:
        if sym not in data:
            continue
        df = data[sym]
        signal = df["date"][
            df["date"] < for_date
        ].max()  # the session whose close produced the setup
        if pd.isna(signal):
            continue
        plan = {"plan_entry": entry, "stop": stop, "target": target}
        status = paper_status(df, signal, entry, stop, target)
        out.append({"id": sid, "symbol": sym, "screener": sc, "signal": signal, **plan, **status})
    res = pd.DataFrame(out)
    if not res.empty:
        # cast: pandas-stubs types to_sql's con via sqlalchemy (not installed) -> Unknown
        cast(_SqliteWritable, res).to_sql("paper", wl_con, if_exists="replace", index=False)
    return res


def report(res: pd.DataFrame, today: str) -> str:
    if res.empty:
        return "PAPER: no setups from the tested screeners yet"
    lines = [f"PAPER {today} (confirmed-close entry, 3R target, 40-session max)"]
    for st in ("open", "pending", "closed"):
        g = res[res["status"] == st]
        if g.empty:
            continue
        if st == "open":
            lines += [
                f"OPEN {r.symbol} ({r.screener}) in {r.fill_date} @ {r.entry:.2f}"
                f"  SL {r.stop}  T {r.target}  last {r.last:.2f} ({r.r:+.2f}R)"
                for r in g.itertuples()
            ]
        elif st == "pending":
            names = ", ".join(f"{r.symbol} > {r.plan_entry}" for r in g.itertuples())
            lines.append(f"WAITING for a close above entry on 1.5x volume: {names}")
        else:
            lines.append(
                f"CLOSED {len(g)}: total {g['r'].sum():+.2f}R, win {100 * (g['r'] > 0).mean():.0f}%"
            )
    return "\n".join(lines)
