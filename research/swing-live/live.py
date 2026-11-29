"""Paper forward test of two swing books on NSE, driven by n8n. README.md is the runbook.

Books (rules and exits exactly as research/swing-screeners/swing.py, variants 18 and 17):
  SB4CEKN  Stockbee 4% breakout, only while NIFTYBEES' Kalman Trend Levels trend is up;
         bought at the 15:20 IST price on the breakout day; stop = day low;
         5-session time exit unless the close reaches +5%, then exit on a close below EMA20.
  MIXRE  Stockbee EP scan + neglect filter + Nifty uptrend, signalled after the close and
         bought at the next open; SMA20 trail, switching to EMA20 once +5%.

Jobs (python live.py JOB, or POST /job/JOB on serve.py):
  open   09:20  fill pending MIXRE entries at today's open (Dhan quote)
  close  15:20  SB4CEKN scan on today's partial bar (Dhan quotes) and paper entries
  eod    16:30  refresh daily history (yfinance), MIXRE signals, replay exits, close trades
  report Fri    scorecard against the backtest
  bootstrap     first run only: cache daily history (outside 09:00-15:45 on weekdays)

No orders are sent. Dhan credentials come from DHAN_CLIENT_ID / DHAN_ACCESS_TOKEN.
"""

import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "swing-screeners"))
swing = __import__("swing")  # also puts the engine (run, dip) on sys.path via SSB
run = swing.run

STATE = Path(os.environ.get("SWING_STATE", HERE / "state"))
IST = ZoneInfo("Asia/Kolkata")
CAPITAL = float(os.environ.get("SWING_CAPITAL", 1_000_000))  # paper capital per book
BOOKS = {"SB4CEKN": swing.BOOKS["SB4CEKN"][0], "MIXRE": swing.mixr}
BACKTEST = {"SB4CEKN": (34.2, 0.85), "MIXRE": (34.1, 1.16)}  # dev 2016-23 win %, mean ret %
MAX_POS, WEIGHT, RISK, CAP = 10, 0.10, 0.005, 0.20  # as swing.portfolio
CFG = run.MARKETS["india"]
COLS = ["book", "ticker", "signal_date", "entry_date", "entry", "stop", "qty", "rs", "status"]
DHAN = "https://api.dhan.co/v2/marketfeed/quote"
SCRIP = "https://images.dhan.co/api-data/api-scrip-master.csv"
SCRIP_TIMEOUT = 60  # seconds; the job holds serve.LOCK while it waits


# ---------------------------------------------------------------- data


def dhan_ids():
    """yfinance ticker -> Dhan NSE_EQ security id, from the public scrip master (cached daily)."""
    path = STATE / "scrip.csv"
    if not path.exists() or date.fromtimestamp(path.stat().st_mtime) < date.today():
        # timeout + tmp-then-rename: a stalled or cut download never becomes today's cache
        with urllib.request.urlopen(SCRIP, timeout=SCRIP_TIMEOUT) as r:
            body = r.read()  # short of Content-Length raises IncompleteRead
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)
    m = pd.read_csv(path, low_memory=False)
    m = m[(m.SEM_EXM_EXCH_ID == "NSE") & (m.SEM_SEGMENT == "E") & (m.SEM_SERIES == "EQ")]
    return dict(zip(m.SEM_TRADING_SYMBOL + ".NS", m.SEM_SMST_SECURITY_ID.astype(int), strict=True))


def dhan_quotes(ids):
    """{security id: quote dict} for NSE_EQ ids; 1000 per call, 1 call per second (Dhan docs)."""
    head = {
        "access-token": os.environ["DHAN_ACCESS_TOKEN"],
        "client-id": os.environ["DHAN_CLIENT_ID"],
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    out, ids = {}, sorted(set(ids))
    for k in range(0, len(ids), 1000):
        if k:
            time.sleep(1.1)
        body = json.dumps({"NSE_EQ": ids[k : k + 1000]}).encode()
        req = urllib.request.Request(DHAN, data=body, headers=head, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            out.update(parse_quotes(json.load(r)))
    return out


def parse_quotes(resp):
    """Dhan /marketfeed/quote JSON -> {id: dict(o, h, l, c, v, ltt)}; c is the last price."""
    if resp.get("status") != "success":
        raise RuntimeError(f"Dhan quote failed: {str(resp)[:200]}")
    out = {}
    for sid, q in resp["data"].get("NSE_EQ", {}).items():
        o = q["ohlc"]
        out[int(sid)] = dict(
            o=o["open"],
            h=o["high"],
            l=o["low"],
            c=q["last_price"],
            v=q["volume"],
            ltt=q.get("last_trade_time", ""),
        )
    return out


def traded_today(quotes, today):
    """True when at least one quote traded today (False on holidays and weekends)."""
    stamp = today.strftime("%d/%m/%Y")
    return any(str(q["ltt"]).startswith(stamp) and q["c"] > 0 for q in quotes.values())


def history(days=600):
    """Daily bars for every NSE EQ name plus Nifty and NIFTYBEES (yfinance, unadjusted)."""
    import yfinance as yf

    tick, sectors, _ = run.universe("nse_all")
    syms = sorted(set(tick) | {CFG["bench"], CFG["index"]})
    start = (date.today() - timedelta(days=days)).isoformat()
    raw = yf.download(syms, start=start, auto_adjust=False, progress=False, threads=True)
    fields = ("Open", "High", "Low", "Close", "Adj Close", "Volume")
    px = {f: raw[f].reindex(columns=syms) for f in fields}
    d = {"px": px, "tick": tick, "sectors": sectors, "mem": None}
    pd.to_pickle(d, STATE / "hist.pkl")
    return d


def append_bar(px, day, bars):
    """Copy of px with a row for `day` from {yf ticker: dict(o, h, l, c, v)}; others NaN."""
    day = pd.Timestamp(day)
    keys = {"Open": "o", "High": "h", "Low": "l", "Close": "c", "Adj Close": "c", "Volume": "v"}
    out = {}
    for f, df in px.items():
        row = pd.DataFrame(
            [{t: bars[t][keys[f]] for t in bars if t in df.columns}], index=[day]
        ).reindex(columns=df.columns)
        out[f] = pd.concat([df[df.index < day], row]) if f in keys else df
    return out


def panel(d):
    """The backtest panel (run.prepare on 'nse_all') built from in-memory bars."""
    run.load = lambda _market: d  # shortcut: reuse prepare() unchanged; no cache file read
    run.END = "2100-01-01"
    run.sector_rank = lambda *_a, **_k: (None, {})  # unused by these books, and the slow step
    return run.prepare("nse_all")


# ---------------------------------------------------------------- ledger


def ledger():
    path = STATE / "ledger.csv"
    if not path.exists():
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(path, dtype={"status": str, "entry_date": object, "signal_date": object})


def save(df):
    df.to_csv(STATE / "ledger.csv", index=False)


def closed_path():
    return STATE / "closed.csv"


def equity(book):
    """Paper capital + realised P&L of the book's closed trades."""
    p = closed_path()
    if not p.exists():
        return CAPITAL
    c = pd.read_csv(p)
    return CAPITAL + float(c.loc[c.book == book, "pnl"].sum())


def size(book, entry, stop, eq, cash):
    """Shares to buy: 10% of equity (SB4CEKN) or 0.5% risk capped at 20% (MIXRE), within cash."""
    fill = entry * (1 + CFG["slip"])
    budget = WEIGHT * eq if book == "SB4CEKN" else min(RISK * eq / (entry - stop) * entry, CAP * eq)
    return int(np.floor(min(budget, cash / 1.002) / fill))


def cash_left(book, led):
    """Equity minus cost of the book's open positions (paper, no margin)."""
    o = led[(led.book == book) & (led.status == "open")]
    return equity(book) - float((o.entry * o.qty).sum()) * (1 + CFG["slip"])


def pick(cands, held, slots):
    """Highest-RS candidates not already held, up to the free slots."""
    c = [x for x in sorted(cands, key=lambda x: -x["rs"]) if x["ticker"] not in held]
    return c[: max(slots, 0)]


def pnl(qty, entry, legs):
    """Net P&L and return % of a long with costs; legs are swing.run_exit legs."""
    fill = entry * (1 + CFG["slip"])
    cost = qty * fill + CFG["fees"]("buy", qty * fill)
    left, net = qty, 0.0
    for k, (_b, px, frac, _why) in enumerate(legs):
        q = left if k == len(legs) - 1 else np.floor(qty * frac)
        f = px * (1 - CFG["slip"])
        net += q * f - CFG["fees"]("sell", q * f)
        left -= q
    return net - cost, 100 * (net / cost - 1)


def replay(a, row):
    """swing.run_exit legs for a ledger row on ticker arrays `a`; None if entry bar missing."""
    dates = pd.DatetimeIndex(a["dates"])
    sig, ent = pd.Timestamp(row["signal_date"]), pd.Timestamp(row["entry_date"])
    if ent not in dates or sig not in dates:
        return None
    t, e = dates.get_loc(sig), dates.get_loc(ent)
    ex = swing.BOOKS[row["book"]][2]
    trail = a[ex["trail"]] if "trail" in ex else None
    kw = {
        k: (a[v] if k.endswith("_trail") else v)
        for k, v in ex.items()
        if k not in ("trail", "gate")
    }
    return swing.run_exit(
        a["o"], a["l"], a["c"], e, float(row["entry"]), float(row["stop"]), t + 1, trail=trail, **kw
    )


def is_closed(legs):
    return legs is not None and legs[-1][3] != "open_at_end"


# ---------------------------------------------------------------- jobs


def signals(P, book, day):
    """Today's candidates for one book: [{ticker, rs, stop, close}] on bar `day`."""
    out = []
    for tk in P["tick"]:
        if day not in P["ok"].index or not bool(P["ok"].at[day, tk]):
            continue
        a = swing.arrays(P, tk)
        if len(a["c"]) < 300 or pd.Timestamp(a["dates"][-1]) != day:
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            if not BOOKS[book](a)[-1]:
                continue
        out.append(dict(ticker=tk, rs=float(a["rs"][-1]), stop=float(a["l"][-1]), close=a["c"][-1]))
    return out


def job_close(now):
    today = pd.Timestamp(now.date())
    if not (STATE / "hist.pkl").exists():
        return "No history cache yet: run the bootstrap job once (after 15:45 or on a weekend)."
    d = pd.read_pickle(STATE / "hist.pkl")
    P0 = panel(d)
    last = P0["ok"].index[-1]
    liquid = [t for t in P0["tick"] if bool(P0["ok"].at[last, t])]
    ids = dhan_ids()
    want = {t: ids[t] for t in [*liquid, CFG["bench"]] if t in ids}
    q = dhan_quotes(want.values())
    if not traded_today(q, now.date()):
        return f"{now:%d %b} 15:20: market closed, nothing done."
    bars = {t: q[i] for t, i in want.items() if i in q and q[i]["c"] > 0}
    P = panel({**d, "px": append_bar(d["px"], today, bars)})
    led = ledger()
    held = set(led.loc[(led.book == "SB4CEKN") & (led.status == "open"), "ticker"])
    eq, cash = equity("SB4CEKN"), cash_left("SB4CEKN", led)
    lines, new = [f"SB4CEKN 15:20 {now:%d %b}: paper buys at the last price"], []
    for c in pick(signals(P, "SB4CEKN", today), held, MAX_POS - len(held)):
        qty = size("SB4CEKN", c["close"], c["stop"], eq, cash)
        if qty < 1 or c["close"] <= c["stop"]:
            continue
        cash -= qty * c["close"] * 1.002
        new.append(
            dict(
                book="SB4CEKN",
                ticker=c["ticker"],
                signal_date=today.date(),
                entry_date=today.date(),
                entry=c["close"],
                stop=c["stop"],
                qty=qty,
                rs=c["rs"],
                status="open",
            )
        )
        lines.append(f"BUY {c['ticker'][:-3]} {qty} @ {c['close']:.2f} stop {c['stop']:.2f}")
    if new:
        save(pd.concat([led, pd.DataFrame(new)], ignore_index=True))
    lines += due_today(P, ledger(), "SB4CEKN")
    return "\n".join(lines if len(lines) > 1 else [*lines, "no new signals"])


def due_today(P, led, book):
    """Open positions whose replay on today's partial bar exits at today's close (sell by 15:30)."""
    out = []
    for _, r in led[(led.book == book) & (led.status == "open")].iterrows():
        a = swing.arrays(P, r.ticker)
        legs = replay(a, r)
        if is_closed(legs) and legs[-1][3] == "time" and legs[-1][0] == len(a["c"]) - 1:
            out.append(f"SELL {r.ticker[:-3]} at the close (5-session time exit)")
    return out


def job_eod(now):
    if now.weekday() < 5 and (now.hour, now.minute) < (15, 45):
        return f"{now:%d %b %H:%M}: EOD refused before 15:45 IST (today's bar is not final)."
    today = pd.Timestamp(now.date())
    d = history()
    P = panel(d)
    if P["c"].index[-1] != today:
        return f"{now:%d %b} EOD: no bar for today (holiday or data late); nothing done."
    led = ledger()
    lines = [f"EOD {now:%d %b}"]
    keep, done = [], []
    for _, r in led.iterrows():
        if r.status != "open":
            keep.append(r)
            continue
        legs = replay(swing.arrays(P, r.ticker), r)
        if not is_closed(legs):
            keep.append(r)
            continue
        a = swing.arrays(P, r.ticker)
        p, ret = pnl(r.qty, r.entry, legs)
        exit_day = pd.Timestamp(a["dates"][legs[-1][0]]).date()
        done.append(
            {
                **r.to_dict(),
                "exit_date": exit_day,
                "exit": legs[-1][1],
                "reason": legs[-1][3],
                "pnl": round(p, 2),
                "ret_pct": round(ret, 3),
            }
        )
        lines.append(f"CLOSED {r.book} {r.ticker[:-3]} {legs[-1][3]} {ret:+.1f}% (Rs {p:+,.0f})")
    if done:
        old = pd.read_csv(closed_path()) if closed_path().exists() else pd.DataFrame()
        pd.concat([old, pd.DataFrame(done)], ignore_index=True).to_csv(closed_path(), index=False)
    led = pd.DataFrame(keep, columns=COLS)
    held = set(led.loc[(led.book == "MIXRE") & (led.status.isin(["open", "pending"])), "ticker"])
    pend = []
    for c in pick(signals(P, "MIXRE", today), held, MAX_POS - len(held)):
        pend.append(
            dict(
                book="MIXRE",
                ticker=c["ticker"],
                signal_date=today.date(),
                entry_date=None,
                entry=None,
                stop=c["stop"],
                qty=None,
                rs=c["rs"],
                status="pending",
            )
        )
        lines.append(
            f"MIXRE watch {c['ticker'][:-3]}: buy at tomorrow's open, stop {c['stop']:.2f}"
        )
    save(pd.concat([led, pd.DataFrame(pend, columns=COLS)], ignore_index=True))
    lines.append(status_line(ledger(), P))
    return "\n".join(lines)


def job_open(now):
    led = ledger()
    pend = led[led.status == "pending"]
    if pend.empty:
        return f"{now:%d %b} 09:20: no pending MIXRE entries."
    ids = dhan_ids()
    q = dhan_quotes([ids[t] for t in pend.ticker if t in ids])
    if not traded_today(q, now.date()):
        return f"{now:%d %b} 09:20: market closed, pending entries kept."
    eq, cash = equity("MIXRE"), cash_left("MIXRE", led)
    lines = [f"MIXRE 09:20 {now:%d %b}: paper buys at the open"]
    for i, r in pend.iterrows():
        o = q.get(ids.get(r.ticker, -1), {}).get("o", 0.0)
        qty = size("MIXRE", o, r.stop, eq, cash) if o > r.stop else 0
        if qty < 1:
            led.loc[i, "status"] = "skipped"
            lines.append(f"SKIP {r.ticker[:-3]}: open {o:.2f} at or below stop {r.stop:.2f}")
            continue
        cash -= qty * o * 1.002
        led.loc[i, ["entry_date", "entry", "qty", "status"]] = [now.date(), o, qty, "open"]
        lines.append(f"BUY {r.ticker[:-3]} {qty} @ {o:.2f} stop {r.stop:.2f}")
    save(led)
    return "\n".join(lines)


def status_line(led, P):
    """Open positions and realised P&L per book, marked at the last close."""
    out = []
    c = (
        pd.read_csv(closed_path())
        if closed_path().exists()
        else pd.DataFrame(columns=["book", "pnl"])
    )
    for b in BOOKS:
        o = led[(led.book == b) & (led.status == "open")]
        mtm = sum(
            (P["c"][t].ffill().iloc[-1] - e) * q
            for t, e, q in zip(o.ticker, o.entry, o.qty, strict=True)
        )
        done = c.loc[c.book == b, "pnl"].sum()
        out.append(f"{b}: {len(o)} open (Rs {mtm:+,.0f} open P&L), realised Rs {done:+,.0f}")
    return "\n".join(out)


def job_report(now):
    p = closed_path()
    c = pd.read_csv(p) if p.exists() else pd.DataFrame(columns=["book", "ret_pct", "pnl"])
    lines = [f"Weekly scorecard {now:%d %b} (paper; backtest dev 2016-23 in brackets)"]
    for b, (win, mean) in BACKTEST.items():
        r = c.loc[c.book == b, "ret_pct"]
        if r.empty:
            lines.append(f"{b}: no closed trades yet")
            continue
        lines.append(
            f"{b}: {len(r)} closed, win {100 * (r > 0).mean():.0f}% ({win}%), "
            f"mean {r.mean():+.2f}% ({mean:+.2f}%), P&L Rs {c.loc[c.book == b, 'pnl'].sum():+,.0f}"
        )
    lines.append("Under 30 closed trades per book the comparison is noise.")
    return "\n".join(lines)


def job_bootstrap(now):
    if now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) < (15, 45):
        return (
            "Bootstrap refused during market hours: yfinance would include today's unfinished bar."
        )
    d = history()
    c = d["px"]["Close"]
    return f"History cached: {c.shape[1]} symbols, {c.index[0]:%d %b %Y} to {c.index[-1]:%d %b %Y}."


JOBS = {
    "open": job_open,
    "close": job_close,
    "eod": job_eod,
    "report": job_report,
    "bootstrap": job_bootstrap,
}


def main(name):
    STATE.mkdir(parents=True, exist_ok=True)
    return JOBS[name](datetime.now(IST))


if __name__ == "__main__":
    print(main(sys.argv[1]))
