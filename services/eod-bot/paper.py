"""Paper trading of the backtested rules on EOD data.

Breakouts: confirmed-close entry -> stop / 3R / 40-session exit, replayed through
backtest.simulate. Rotation: regime_matrix.rot_picks at each month-end close, bought at the next
open. Both replay stored daily bars, so paper follows the exact backtest rules (no separate live
logic to drift). Run after `bot.py screen` has stored today's candles.
"""

import sqlite3
from typing import Any, Literal, Protocol, cast

import backtest as bt
import nse_eod
import pandas as pd
import regime_matrix as rm

SCREENERS = ("tight_flag", "bottom_flag", "qm_breakout")  # the ones with a tested paper rule
LOOKBACK_DAYS = 120  # setups older than this are settled and stay in the table
ROT_START = "2026-11-28"  # rotation paper counts month-ends after go-live; earlier = backtest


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
    o, h, lo = (df[k].to_numpy(float) for k in ("open", "high", "low"))
    cf = bt.confirm_fill(c, v, avg_v, t, entry, lo, stop)
    if cf is None:
        waited = len(dates) - 1 - t
        if (lo[t + 1 : t + 1 + bt.ENTRY_WINDOW] <= stop).any():
            return {"status": "cancelled", "waited": waited}
        return {"status": "expired" if waited >= bt.ENTRY_WINDOW else "pending", "waited": waited}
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
        "sim_stop": tr["stop"],
        "sim_target": tr["target"],
    }


def run(eod_con: nse_eod.Con, wl_con: sqlite3.Connection, today: str) -> pd.DataFrame:
    """Replay recent setups from the watchlist; store and return their paper status."""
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
                f"  SL {r.sim_stop:.2f}  T {r.sim_target:.2f}  last {r.last:.2f} ({r.r:+.2f}R)"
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


def rotation_book(
    close: pd.DataFrame, open_: pd.DataFrame, turnover: pd.DataFrame, next_session: str
) -> list[dict[str, Any]]:
    """One row per paper month since ROT_START: rebalance (orders for the next open), open (marked
    at the last close) or closed (sold at the open after the next month-end). next_session: the
    trading date after the last bar; tells whether the last bar closed its month."""
    idx = close.index
    ends = rm.month_ends(idx)
    if ends and ends[-1] == len(idx) - 1 and next_session[:7] == str(idx[-1])[:7]:
        ends = ends[:-1]  # last bar is mid-month
    z, last = rm.momentum_z(close), close.ffill()
    out: list[dict[str, Any]] = []
    prev: set[str] = set()
    for k, t in enumerate(ends):
        got = rm.rot_picks(z, turnover, t)
        if got is None or str(idx[t]) < ROT_START:
            continue
        picks, univ = got
        row: dict[str, Any] = {
            "signal": str(idx[t]),
            "picks": ",".join(sorted(picks)),
            "buy": ",".join(sorted(picks - prev)),
            "sell": ",".join(sorted(prev - picks)),
            "status": "rebalance",
        }
        if t + 1 < len(idx):
            t2 = ends[k + 1] if k + 1 < len(ends) else None
            if t2 is not None and t2 + 1 < len(idx):
                sell = open_.iloc[t2 + 1].fillna(last.iloc[t2])  # delisted/halted: last close
                row.update(status="closed", exit_date=str(idx[t2 + 1]))
            else:
                sell = last.iloc[-1]
                row["status"] = "open"
            rr = sell / open_.iloc[t + 1] - 1
            changed = len(picks - prev) / rm.ROT_N
            row.update(entry_date=str(idx[t + 1]),
                       r=100 * (rr[list(picks)].mean() - rm.COST * changed),
                       bench=100 * rr[univ].mean())  # fmt: skip
        out.append(row)
        prev = picks
    return out


def rotation_run(
    eod_con: nse_eod.Con, wl_con: sqlite3.Connection
) -> tuple[pd.DataFrame, list[str]]:
    """Rotation paper book (stored to watchlist.db) and today's would-be picks."""
    data = rm.stocks_only(nse_eod.load(eod_con, min_sessions=300), nse_eod.listings(eod_con))
    close, open_, turnover = rm.panels(data)
    nxt = (pd.Timestamp(str(close.index[-1])) + pd.offsets.BDay(1)).date().isoformat()
    res = pd.DataFrame(rotation_book(close, open_, turnover, nxt))
    got = rm.rot_picks(rm.momentum_z(close), turnover, len(close) - 1)
    preview = sorted(got[0]) if got else []
    if not res.empty:
        reg = bt.regime_features(eod_con, [str(d) for d in res["signal"]])
        res = res.join(reg[["exposure"]], on="signal")
        cast(_SqliteWritable, res).to_sql(
            "rotation_paper", wl_con, if_exists="replace", index=False
        )
    return res, preview


def rotation_report(res: pd.DataFrame, preview: list[str]) -> str:
    lines = [f"ROTATION PAPER (top {rm.ROT_N} of {rm.ROT_UNIV} most traded, 6m+12m momentum)"]
    if res.empty:
        lines.append(f"starts with the first month-end close after {ROT_START}")
        lines.append("top picks at the last close: " + ", ".join(preview))
        return "\n".join(lines)
    for r in res[res["status"] == "rebalance"].itertuples():
        brake = "  [risk-off: the cash variant stays flat]" if r.exposure == 0 else ""
        lines.append(f"REBALANCE at next open (signal {r.signal}, exposure {r.exposure}): "
                     f"BUY {r.buy or '-'}; SELL {r.sell or '-'}{brake}")  # fmt: skip
    for r in res[res["status"] == "open"].itertuples():
        lines.append(f"HOLDING since {r.entry_date}: {r.r:+.2f}% vs basket {r.bench:+.2f}%")
    c = res[res["status"] == "closed"]
    if not c.empty:
        cash = c["r"].where(c["exposure"] > 0, 0.0)
        lines.append(f"CLOSED {len(c)} months: always {c['r'].sum():+.1f}%, cash-in-risk-off "
                     f"{cash.sum():+.1f}%, basket {c['bench'].sum():+.1f}%")  # fmt: skip
    return "\n".join(lines)
