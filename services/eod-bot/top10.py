"""Top 10 setups for the next session, their live entry triggers, and a TradingView watchlist.

Source: the latest batch in watchlist.db (`bot.py screen` writes it after each close). It is the
only file that holds the next session's setups: backtest.py never emits a hit on the last bar.
Ranking reuses the backtest's definitions: strategies.top_n (confluence, then mean RS), RS from
ranker.rs, the market switch from strategies.timing_ok. Episodic pivots rank first: they are the
only screeners with positive net R in the backtest. Nothing here places an order.
"""

import datetime as dt
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import core
import entries
import pandas as pd
import ranker
import regime
import store
import strategies

IST = ZoneInfo("Asia/Kolkata")
OPEN, CLOSE = dt.time(9, 15), dt.time(15, 30)
MIN_SESSIONS = 300  # backtest.main loads symbols with >= 300 sessions; RS and breadth use those
OR_MINUTES = 5  # strong start reads the first 5-minute candle, as `bot.py strongstart` does
MAX_STOP = 0.08  # wider stops: EP/GARP setups 3-8% wide made +0.6%/trade, 1% risk sizes them


def latest_batch(db: Path = store.DB) -> pd.DataFrame:
    """The most recent NSE batch of setups (any for_date), read-only."""
    if not db.exists():
        return pd.DataFrame()
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = store.latest_batch(con, "9999-12-31", "NSE")
    finally:
        con.close()
    return pd.DataFrame([dict(r) for r in rows])


def stocks(symbols: Iterable[str], lists: Mapping[str, set[str]] | None) -> set[str]:
    """The backtest's universe: drop ETFs, liquid/gold funds and rights (regime_matrix.is_fund).
    lists None: listings unavailable, funds stay in."""
    import regime_matrix as rm

    if lists is None:
        return set(symbols)
    return {s for s in symbols if not rm.is_fund(s, lists["equity"], lists["etf"])}


def rs_at(close: pd.DataFrame, date: str) -> pd.DataFrame:
    """RS percentiles per symbol at one close: index symbol, columns rs_rank/rs_21/rs_5."""
    return pd.DataFrame({k: f.loc[date] for k, f in ranker.rs(close).items()})


def timing_at(nifty: pd.DataFrame, close: pd.DataFrame, date: str) -> dict[str, Any]:
    """The market switch at one close, from the same inputs backtest.regime_features uses."""
    ix = core.add_indicators(nifty).set_index("date")
    ix = ix[ix.index <= date]
    if len(ix) < 56:
        return {"ok": None, "why": "need 56 Nifty sessions"}
    e = ix.iloc[-1]
    row = {
        "nifty_ext50": float(e["close"] / e["sma_50"] - 1),
        "nifty_sma20_up": float(e["sma_20"] > ix["sma_20"].iloc[-6]),
        "t2108": float(regime.breadth(close)["t2108"].loc[date]),
    }
    ok = bool(strategies.timing_ok(pd.DataFrame([row])).iloc[0])
    return {**row, "ok": ok, "asof": str(ix.index[-1])}


def select(batch: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Only setups with an edge in the backtest: episodic pivots, or GARP stocks (garp.as_of
    sets `garp`), and a stop no wider than MAX_STOP below the entry. Returns kept rows + counts."""
    b = batch if "garp" in batch else batch.assign(garp=False)
    edge = b["screener"].isin(strategies.EP) | b["garp"].eq(True)
    keep = edge & (batch["stop"] - batch["entry"]).abs().le(batch["entry"] * MAX_STOP)  # long+short
    counts = {"batch": len(batch), "edge": int(edge.sum()), "kept": int(keep.sum())}
    return batch[keep.to_numpy()], counts


def pct(x: Any) -> str:
    return "n/a" if pd.isna(x) else f"{100 * x:+.0f}%"


def reason(r: Mapping[str, Any]) -> str:
    if r["ep"]:
        tier = "episodic pivot"
    elif r.get("garp") is True:
        tier = (f"GARP: net income {pct(r['ni_g'])}, revenue {pct(r['rev_g'])}"
                f" (FY {r['fy_end']}), PEG {r['peg']:.1f}")  # fmt: skip
    else:
        tier = "no EP today; this screener has no positive net R"
    rs = (
        "RS n/a"
        if pd.isna(r["rs"])
        else f"RS {100 * r['rs']:.0f} (1w {100 * r['rs_5']:.0f}, 1m {100 * r['rs_21']:.0f},"
        f" 3m {100 * r['rs_rank']:.0f})"
    )
    also = f"; also {', '.join(r['also'])}" if r["also"] else ""
    return f"{tier}; {int(r['confluence'])} screener(s) in 14 days; {rs}{also}"


def rank(batch: pd.DataFrame, history: pd.DataFrame, rs: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """batch: today's setups (symbol, screener, levels) signalled at `signal`. history: earlier
    hits (date, symbol, screener) for confluence. Episodic pivots first, each tier by top_n."""
    if batch.empty:
        return batch
    t = batch.join(rs, on="symbol")
    today = t.assign(date=t["signal"])[["date", "symbol", "screener"]]
    hits = today if history.empty else pd.concat([history[["date", "symbol", "screener"]], today])
    t = t.assign(confluence=ranker.confluence(hits, t), ep=t["screener"].isin(strategies.EP))
    screens = t.groupby("symbol")["screener"].agg(list)
    ep = strategies.top_n(t[t["ep"]], n)
    rest = strategies.top_n(t[~t["ep"] & ~t["symbol"].isin(ep["symbol"])], n - len(ep))
    out = pd.concat([ep, rest], ignore_index=True)
    out = out.assign(
        rs=out[["rs_5", "rs_21", "rs_rank"]].mean(axis=1),
        also=[
            [s for s in screens[sym] if s != sc]
            for sym, sc in zip(out["symbol"], out["screener"], strict=True)
        ],
    )
    return out.assign(
        reason=[reason(r) for r in out.to_dict("records")], rank=range(1, len(out) + 1)
    )


VALUE_COLS = ["ok", "pe_now", "pe_median", "pb_now", "pb_median", "eps_at_peak"]


def value_flags(path: Path) -> dict[str, dict[str, Any]]:
    """fundamentals.py's value check per symbol (EPS at a peak, P/E and P/B under their own
    ~4-year median). Never backtested: today's snapshot only, shown as information."""
    if not path.exists():
        return {}
    f = pd.read_csv(path).drop_duplicates("symbol", keep="last").set_index("symbol")[VALUE_COLS]
    return {
        str(s): {
            str(k): bool(v) if k in ("ok", "eps_at_peak") else (None if pd.isna(v) else float(v))
            for k, v in r.items()
        }
        for s, r in f.iterrows()
    }


def tv_symbol(symbol: str) -> str:
    """NSE symbol -> TradingView ticker. UNVERIFIED: TradingView spells M&M as M_M and
    BAJAJ-AUTO as BAJAJ_AUTO (`&` and `-` become `_`); not checked against TradingView itself."""
    return "NSE:" + symbol.replace("&", "_").replace("-", "_")


def tv_watchlist(symbols: Iterable[str]) -> str:
    """Comma-separated tickers, the text TradingView's "Import list" reads from a .txt file."""
    return ",".join(dict.fromkeys(tv_symbol(s) for s in symbols))


def market_open(now: dt.datetime) -> bool:
    """NSE cash session, Mon-Fri 09:15-15:30 IST.
    shortcut: exchange holidays count as open (LTP then just sits at the last close); add the NSE
    holiday list when one is kept in the repo."""
    t = now.astimezone(IST)
    return t.weekday() < 5 and OPEN <= t.time() <= CLOSE


def strong_start_row(
    base: Mapping[str, Any], sig: Mapping[str, Any], tick: float
) -> dict[str, Any]:
    """The strong-start setup that `bot.py strongstart` would move this row to: opening-range
    entry and stop, target keeping the original reward:risk (entries.retarget)."""
    target = entries.retarget(
        sig["entry"], sig["stop"], base["entry"], base["stop"], base["target"], tick
    )
    return {
        **base,
        "entry": sig["entry"],
        "stop": sig["stop"],
        "target": target,
        "status": "pending",
    }


def advance(rows: Iterable[dict[str, Any]], prices: Mapping[str, float]) -> list[dict[str, Any]]:
    """One poll: each row steps through core.step's pending -> triggered -> target|stopped
    machine at its symbol's LTP (the watcher's rule: a buy-stop triggers when LTP >= entry).
    Mutates and returns the rows that saw an event this poll."""
    fired: list[dict[str, Any]] = []
    for r in rows:
        p = prices.get(r["symbol"])
        if p is None:
            continue
        r["ltp"] = p
        if core.advance([r], p):
            fired.append(r)
    return fired
