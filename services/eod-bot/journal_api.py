"""Read-only JSON API for the journal UI (apps/journal).

    uv run uvicorn journal_api:app --port 8765

Reads backtest_signals.csv, backtest_trades.csv, intraday_trades.csv, playbook.json, config.yaml
and the ui/*.parquet bar snapshots (ui_export.py). Files are re-read when their mtime changes, so
a fresh backtest shows up without a restart. Never opens market.duckdb.
"""

import datetime as dt
import functools
import json
import threading
import time
from pathlib import Path
from typing import Any

import duckdb
import garp
import learn
import pandas as pd
import ranker
import strategies
import top10
import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

HERE = Path(__file__).parent
FILES = {
    "hits": HERE / "backtest_signals.csv",
    "trades": HERE / "backtest_trades.csv",
    "intraday": HERE / "intraday_trades.csv",
}
UI = HERE / "ui"
WATCHLIST = HERE / "watchlist.db"
FUNDAMENTALS = HERE / "fundamentals.csv"  # fundamentals.py's value check, a dated snapshot
GARP_RAW = garp.RAW  # garp.py fetch: yearly statements, read point in time
_cache: dict[str, tuple[float, pd.DataFrame]] = {}

app = FastAPI(title="swing journal", docs_url="/api/docs")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3100"], allow_methods=["GET"])


TRADE_COLS = ["mode", "symbol", "fill", "exit_date", "open", "net_r"]


def frame(name: str) -> pd.DataFrame:
    """CSV as a DataFrame, re-read when the file changes; trades get net R (after cost).
    A missing trades file is an empty frame WITH the columns the endpoints filter on."""
    p = FILES[name]
    if not p.exists():
        empty = pd.DataFrame(columns=TRADE_COLS).astype({"open": bool, "net_r": float})
        return empty if name == "trades" else pd.DataFrame()
    m = p.stat().st_mtime
    if name not in _cache or _cache[name][0] != m:
        df = pd.read_csv(p)
        if name == "trades":
            df = df.assign(net_r=learn.net_r(df), open=df["open"].astype(bool))
        _cache[name] = (m, df)
    return _cache[name][1]


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty:
        return []
    return json.loads(df.to_json(orient="records", double_precision=6))


def screeners() -> list[dict[str, Any]]:
    cfg: dict[str, list[dict[str, Any]]] = yaml.safe_load((HERE / "config.yaml").read_text())
    keys = ("when", "entry", "stop", "target")
    return [{"name": s["name"], **{k: str(s.get(k, "")) for k in keys},
             "params": s.get("params", {})} for s in cfg["screeners"]]  # fmt: skip


@app.get("/api/meta")
def meta() -> dict[str, Any]:
    t, pb = frame("trades"), HERE / "playbook.json"
    dates = session_dates()
    return {
        "screeners": screeners(),
        "modes": sorted(t["mode"].unique().tolist()),
        "first": dates[0] if dates else None,
        "last": dates[-1] if dates else None,
        "playbook": json.loads(pb.read_text()) if pb.exists() else None,
        "files": {k: (p.stat().st_mtime if p.exists() else None) for k, p in FILES.items()},
        "cost_round_trip": learn.COST,
    }


def session_dates() -> list[str]:
    """Every date with a screener hit, a fill or a closed exit (any mode)."""
    h, t = frame("hits"), frame("trades")
    d = set(t["fill"].astype(str)) | set(t.loc[~t["open"], "exit_date"].astype(str))
    if not h.empty:
        d |= set(h["date"].astype(str))
    return sorted(d)


@app.get("/api/days")
def days(mode: str = "3r") -> list[dict[str, Any]]:
    h, t = frame("hits"), frame("trades")
    t = t[t["mode"].eq(mode)]
    closed = t[~t["open"]]
    out = pd.DataFrame(index=pd.Index(session_dates(), name="date"))
    if not h.empty:
        out["hits"] = h.groupby("date").size()
        out["screeners"] = h.groupby("date")["screener"].nunique()
    out["entered"] = t.groupby("fill").size()
    out["exited"] = closed.groupby("exit_date").size()
    out["net_r"] = closed.groupby("exit_date")["net_r"].sum()
    out = out.reindex(columns=["hits", "screeners", "entered", "exited", "net_r"])
    return records(out.fillna(0).reset_index())


@app.get("/api/symbols")
def symbols() -> list[str]:
    h, t = frame("hits"), frame("trades")
    s: set[str] = set(t["symbol"].astype(str))
    if not h.empty:
        s |= set(h["symbol"].astype(str))
    return sorted(s)


@app.get("/api/day/{date}")
def day(date: str, mode: str = "3r") -> dict[str, Any]:
    h, t, ix = frame("hits"), frame("trades"), frame("intraday")
    t = t[t["mode"].eq(mode)]
    hits = h[h["date"].eq(date)] if not h.empty else h
    if not hits.empty:  # confluence: distinct screeners on the symbol within 14 calendar days
        d = pd.to_datetime(h["date"])
        win = h[(d <= pd.Timestamp(date)) & (d > pd.Timestamp(date) - pd.Timedelta(days=14))]
        conf = win.groupby("symbol")["screener"].nunique()
        hits = hits.assign(confluence=hits["symbol"].map(conf).fillna(1).astype(int))
    # open trades carry the last bar as exit_date: they are held, not exited
    live = (t["fill"] < date) & ((t["exit_date"] > date) | t["open"])
    return {
        "date": date,
        "hits": records(hits),
        "entered": records(t[t["fill"].eq(date)]),
        "exited": records(t[t["exit_date"].eq(date) & ~t["open"]]),
        "holding": records(t[live]),
        "intraday": records(ix[ix["day"].eq(date)]) if not ix.empty else [],
    }


@app.get("/api/trades")
def trades(
    mode: str = "3r",
    screener: str | None = None,
    symbol: str | None = None,
    outcome: str | None = Query(None, pattern="^(win|loss|open)$"),
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    t = frame("trades")
    if t.empty:
        return []
    m = t["mode"].eq(mode)
    if screener:
        m &= t["screener"].eq(screener)
    if symbol:
        m &= t["symbol"].eq(symbol.upper())
    if start:
        m &= t["fill"].ge(start)
    if end:
        m &= t["fill"].le(end)
    if outcome == "open":
        m &= t["open"].astype(bool)
    elif outcome == "win":
        m &= ~t["open"].astype(bool) & t["net_r"].gt(0)
    elif outcome == "loss":
        m &= ~t["open"].astype(bool) & t["net_r"].le(0)
    return records(t[m].sort_values("fill", ascending=False))


@app.get("/api/symbol/{symbol}")
def symbol(symbol: str, mode: str = "3r") -> dict[str, Any]:
    s = symbol.upper()
    h, t, ix = frame("hits"), frame("trades"), frame("intraday")
    return {
        "symbol": s,
        "hits": records(h[h["symbol"].eq(s)]) if not h.empty else [],
        "trades": records(t[t["symbol"].eq(s) & t["mode"].eq(mode)]) if not t.empty else [],
        "intraday": records(ix[ix["symbol"].eq(s)]) if not ix.empty else [],
    }


@app.get("/api/live")
def live_book() -> dict[str, Any]:
    """Positions synced from Dhan and the manager's action log (live.db, read-only here)."""
    import sqlite3

    import live

    if not live.DB.exists():
        return {"positions": [], "actions": [], "synced": None}
    con = sqlite3.connect(f"file:{live.DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    pos = [
        dict(r) for r in con.execute("select * from positions order by state = 'closed', id desc")
    ]
    acts = [dict(r) for r in con.execute("select * from actions order by id desc limit 200")]
    for a in acts:
        a["payload"] = json.loads(a["payload"] or "{}")
        a.pop("response", None)  # raw broker replies stay in the db, not on the page
    return {"positions": pos, "actions": acts, "synced": live.DB.stat().st_mtime}


DEFAULT_BOOK = "C EP, confirm+partial, timing"  # the lead pre-registered hypothesis, not the best


@app.get("/api/book")
def book(name: str = DEFAULT_BOOK, slots: int = Query(5, ge=1, le=50)) -> dict[str, Any]:
    """Equity of one pre-registered book as an account would hold it (learn.portfolio: 1% risk,
    at most `slots` open), against the Nifty over the same span. Not a sum of R across signals."""
    if name not in strategies.BOOKS:
        raise HTTPException(404, f"unknown book {name!r}")
    t = frame("trades")
    out: dict[str, Any] = {"name": name, "books": list(strategies.BOOKS), "slots": slots}
    if t.empty:
        return {**out, "curve": [], "nifty": []}
    h = frame("hits")
    if "confluence" not in t:
        t = t.assign(confluence=ranker.confluence(h, t) if not h.empty else 1)
    g = strategies.select(t, strategies.BOOKS[name])
    bk = learn.portfolio(g, slots=slots)
    lo, hi = str(t["fill"].min()), str(t["exit_date"].max())
    q = "select date, close from {src} where date between ? and ? order by date"
    n = parquet("nifty", q, [lo, hi])
    base = float(n["close"].iloc[0]) if len(n) else float("nan")
    return {
        **out,
        "start": lo,
        "end": hi,
        "trades": bk["trades"],
        "skipped": bk["skipped"],
        "signals": len(g),
        "max_dd": bk["max_dd"],
        "cagr": learn.cagr(bk["equity"], lo, hi),
        "nifty_cagr": learn.cagr(float(n["close"].iloc[-1]) / base, lo, hi) if len(n) else None,
        "curve": [{"date": lo, "value": 100.0}]
        + [{"date": d, "value": 100 * e} for d, e in bk["curve"] if d > lo],
        "nifty": [
            {"date": str(d), "value": 100 * c / base}
            for d, c in zip(n["date"], n["close"], strict=True)
        ],
    }


def parquet(name: str, sql: str, params: list[Any]) -> pd.DataFrame:
    p = UI / f"{name}.parquet"
    if not p.exists():
        raise HTTPException(503, f"{p.name} missing: run `uv run python ui_export.py`")
    return duckdb.connect().execute(sql.replace("{src}", f"'{p.as_posix()}'"), params).df()


@app.get("/api/bars/{symbol}")
def bars(symbol: str, start: str = "1900-01-01", end: str = "2999-12-31") -> list[dict[str, Any]]:
    q = ("select date, open, high, low, close, volume from {src} where symbol = ? "
         "and date between ? and ? order by date")  # fmt: skip
    return records(parquet("bars", q, [symbol.upper(), start, end]))


@app.get("/api/bars15/{symbol}")
def bars15(symbol: str, day: str, source: str | None = None) -> list[dict[str, Any]]:
    q = ("select date, open, high, low, close, volume, source from {src} where symbol = ? "
         "and substr(date, 1, 10) = ? order by source, date")  # fmt: skip
    df = parquet("bars15", q, [symbol.upper(), day])
    if df.empty:
        return []
    src = source or ("dhan" if df["source"].eq("dhan").any() else str(df["source"].iloc[0]))
    return records(df[df["source"].eq(src)])


@app.get("/api/nifty")
def nifty(start: str = "1900-01-01") -> list[dict[str, Any]]:
    q = "select date, close from {src} where date >= ? order by date"
    return records(parquet("nifty", q, [start]))


@app.get("/api/stats")
def stats(mode: str = "3r") -> dict[str, Any]:
    t = frame("trades")
    if t.empty:
        return {"by_screener": [], "equity": [], "exits": []}
    t = t[t["mode"].eq(mode)]
    closed = t[~t["open"].astype(bool)]

    def agg(g: pd.DataFrame) -> "pd.Series[float]":
        r = g["net_r"]
        return pd.Series({"trades": len(r), "win_pct": 100 * float((r > 0).mean()),
                          "mean_r": float(r.mean()), "total_r": float(r.sum()),
                          "avg_hold": float(g["hold"].mean())})  # fmt: skip

    by = closed.groupby("screener").apply(agg).reset_index()
    eq = closed.sort_values("exit_date").assign(cum_r=lambda d: d["net_r"].cumsum())
    exits = closed.groupby("why").agg(n=("net_r", "size"), mean_r=("net_r", "mean")).reset_index()
    return {
        "by_screener": records(by),
        "all": records(agg(closed).to_frame().T) if len(closed) else [],
        "open": int(t["open"].astype(bool).sum()),
        "equity": records(eq[["exit_date", "symbol", "net_r", "cum_r"]]),
        "exits": records(exits),
    }


@functools.cache
def _listings(mtime: float) -> dict[str, set[str]]:
    import nse_eod

    con = duckdb.connect(str(nse_eod.DB), read_only=True)
    try:
        return nse_eod.listings(con)
    finally:
        con.close()


def listings() -> dict[str, set[str]] | None:
    """NSE equity/ETF lists (market.duckdb, read-only). None while a writer holds its lock: the
    universe then keeps funds, and the market switch can differ from the backtest's."""
    import nse_eod

    try:
        return _listings(nse_eod.DB.stat().st_mtime)
    except (OSError, duckdb.Error):
        return None


def now() -> dt.datetime:
    return dt.datetime.now(top10.IST)


LEVELS = ["rank", "symbol", "screener", "side", "entry", "stop", "target", "status", "note"]
RS_COLS = ["rs", "rs_5", "rs_21", "rs_rank", "confluence", "ep", "also", "reason", "value"]
GARP_COLS = ["garp", "ni_g", "rev_g", "roe", "peg", "fy_end"]


@app.get("/api/top10")
def top10_list() -> dict[str, Any]:
    """The next session's top 10 from watchlist.db's latest batch, the market switch at the close
    it was screened on, and a TradingView watchlist string for the same symbols."""
    b = top10.latest_batch(WATCHLIST)
    out: dict[str, Any] = {"source": WATCHLIST.name, "rows": [], "tv": "", "batch": len(b)}
    vals = top10.value_flags(FUNDAMENTALS)
    out["value_asof"] = (
        dt.date.fromtimestamp(FUNDAMENTALS.stat().st_mtime).isoformat() if vals else None
    )
    if b.empty:
        return {**out, "for_date": None, "asof": None, "timing": None, "ep_in_batch": 0}
    for_date = str(b["for_date"].iloc[0])
    q = "select max(date) as d from {src} where date < ?"
    asof = parquet("bars", q, [for_date])["d"].iloc[0]
    if not isinstance(asof, str):
        raise HTTPException(503, f"bars.parquet has no session before {for_date}")
    q = ("select symbol, date, close from {src} where date in (select distinct date from {src} "
         "where date <= ? order by date desc limit 100)")  # fmt: skip
    close = parquet("bars", q, [asof]).pivot(index="date", columns="symbol", values="close")
    q = f"select symbol from {{src}} group by symbol having count(*) >= {top10.MIN_SESSIONS}"
    lists = listings()
    keep = top10.stocks(parquet("bars", q, [])["symbol"], lists)
    close = close[[s for s in close.columns if s in keep]].sort_index()
    nifty = parquet("nifty", "select * from {src} where date <= ? order by date", [asof])
    h = frame("hits")
    b = b.assign(signal=asof, close=b["symbol"].map(close.iloc[-1]))
    years = garp.load(GARP_RAW)
    b = garp.as_of(b, years) if years is not None else b.assign(garp=False)
    picked, counts = top10.select(b)
    ranked = top10.rank(picked, h, top10.rs_at(close, asof))
    value = pd.Series([vals.get(s) for s in ranked["symbol"]], index=ranked.index, dtype=object)
    ranked = ranked.assign(value=value)
    for c in GARP_COLS:  # absent when garp_raw.csv is missing
        if c not in ranked:
            ranked[c] = None
    return {
        **out,
        "for_date": for_date,
        "asof": asof,
        "timing": {**top10.timing_at(nifty, close, asof), "funds_excluded": lists is not None},
        "ep_in_batch": int(b["screener"].isin(strategies.EP).sum()),
        "filter": {**counts, "max_stop": top10.MAX_STOP, "garp_asof": mtime_date(GARP_RAW)},
        "rows": records(ranked[LEVELS + RS_COLS + GARP_COLS]) if len(ranked) else [],
        "tv": top10.tv_watchlist(ranked["symbol"]) if len(ranked) else "",
    }


def mtime_date(p: Path) -> str | None:
    return dt.date.fromtimestamp(p.stat().st_mtime).isoformat() if p.exists() else None


# One poll's state per process: rows advance through core.step across polls, like the watcher.
_live: dict[str, Any] = {"key": None, "insts": None, "buy": {}, "ss": {}}
_live_lock = threading.Lock()  # sync endpoints run in a thread pool: two tabs poll at once


def live_rows(top: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"symbol": s, "ltp": r.get("ltp"), "buy_stop": r, "strong_start": _live["ss"].get(s)}
        for s, r in _live["buy"].items()
        if s in {x["symbol"] for x in top["rows"]}
    ]


@app.get("/api/top10/live")
def top10_live() -> dict[str, Any]:
    """Which top-10 setups have triggered: buy-stop (LTP >= entry) and the strong-start
    opening-range rule. Dhan LTP, read-only; never places an order."""
    with _live_lock:
        return _poll_live()


def _poll_live() -> dict[str, Any]:
    import dhan_io

    top, t = top10_list(), now()
    out: dict[str, Any] = {"for_date": top["for_date"], "polled": t.isoformat(timespec="seconds")}
    if top["for_date"] != _live["key"]:
        _live.update(key=top["for_date"], buy={}, ss={})
    for r in top["rows"]:
        if r["symbol"] not in _live["buy"]:
            levels = ("symbol", "side", "entry", "stop", "target", "status")
            _live["buy"][r["symbol"]] = {k: r[k] for k in levels}
    if not top["rows"]:
        return {**out, "state": "empty", "rows": []}
    if not top10.market_open(t):
        return {**out, "state": "closed", "rows": live_rows(top)}
    if top["for_date"] != t.date().isoformat():
        return {**out, "state": "stale", "rows": live_rows(top)}
    if not dhan_io.has_creds():
        return {**out, "state": "no_creds", "rows": live_rows(top)}
    try:
        dh, _ = dhan_io.client()
        if _live["insts"] is None or _live["insts"][0] != top["for_date"]:
            _live["insts"] = (top["for_date"], dhan_io.instruments())
        insts = _live["insts"][1]
        sid = {s: insts[s]["security_id"] for s in _live["buy"] if s in insts}
        by_sid = dhan_io.ltps(dh, sid.values())
        prices = {s: by_sid[i] for s, i in sid.items() if i in by_sid}
        or_done = dt.datetime.combine(t.date(), top10.OPEN) + dt.timedelta(minutes=top10.OR_MINUTES)
        if t.replace(tzinfo=None) >= or_done:
            strong_starts(dh, insts, sid, t.date())
    except dhan_io.DhanError as e:
        return {**out, "state": "error", "error": str(e), "rows": live_rows(top)}
    top10.advance(
        [*_live["buy"].values(), *(x["row"] for x in _live["ss"].values() if x.get("row"))], prices
    )
    return {**out, "state": "open", "rows": live_rows(top)}


def strong_starts(dh: Any, insts: dict[str, Any], sid: dict[str, str], today: dt.date) -> None:
    """Opening-range check, once per symbol per day (entries.strong_start, as `bot.py
    strongstart`): long rows still pending only; a weak start is recorded with its reason."""
    import dhan_io
    import entries

    for s, base in _live["buy"].items():
        if s in _live["ss"] or s not in sid:
            continue
        if base["side"] != "long" or base["status"] != "pending":
            _live["ss"][s] = {"ok": False, "reason": f"buy-stop already {base['status']}"}
            continue
        try:
            bars = dhan_io.intraday(dh, sid[s], top10.OR_MINUTES)
        except dhan_io.DhanError as e:  # one bad symbol must not abort the rest; retried next poll
            print(f"strong start {s}: {e}")
            continue
        finally:
            time.sleep(dhan_io.HIST_SLEEP)
        if bars.empty or bars["date"].iloc[-1].date() != today:
            continue  # today's opening-range candle not served yet; retry next poll
        tick = insts[s]["tick"]
        sig = entries.strong_start(bars, tick=tick, adr=entries.daily_range(bars))
        row = top10.strong_start_row(base, sig, tick) if sig["ok"] else None
        _live["ss"][s] = {"ok": bool(sig["ok"]), "reason": sig["reason"], "row": row}
