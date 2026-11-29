"""Everything that talks to Dhan (DhanHQ v2). Needs DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in env.

Orders are PAPER by default: the would-be Super Order is logged to dhan_orders.db and the order API
is never called. A real order needs BOTH env DHAN_LIVE=1 AND the CLI flag --live.

dhanhq 2.2.0 uses `match` (Python >= 3.10), so it is imported lazily: pure logic and paper orders
run
on 3.9; data, feed and live orders need a >= 3.10 venv.
"""

import datetime as dt
import io
import json
import os
import sqlite3
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

import core
import notify
import pandas as pd
import requests
import store

if TYPE_CHECKING:
    from dhanhq import DhanContext, dhanhq

ORDERS_DB = Path(__file__).with_name("dhan_orders.db")
SCRIP_URL = (
    "https://images.dhan.co/api-data/api-scrip-master.csv"  # = dhanhq.dhanhq.COMPACT_CSV_URL
)
# string constants verified against dhanhq 2.2.0 dhanhq.py / marketfeed.py
NSE_EQ, BUY, LIMIT, CNC = "NSE_EQ", "BUY", "LIMIT", "CNC"
HIST_SLEEP = 0.25  # UNVERIFIED: Dhan data API rate limit
ORDER_SLEEP = 0.2  # SEBI retail algo: stay well under 10 orders/sec
TAG = "swing"  # correlationId prefix; setup id follows
KILL = Path.home() / ".swing" / "KILL"  # touch it to stop every live send (entries and GTTs)
# shortcut: fixed caps, not config; move to config.yaml when capital or sizing rules change
MAX_NOTIONAL = 200_000.0  # rupees per entry, whatever the risk sizing says
MIN_SL_PCT = 0.003  # a stop closer than 0.3% is a flat opening bar, not a setup

ORDERS_SCHEMA = """
create table if not exists orders(
  id integer primary key,
  ts text not null,
  setup_id integer not null,
  symbol text not null,
  mode text not null,          -- paper | live
  payload text not null,       -- kwargs for dhanhq.place_super_order
  response text,
  status text not null         -- logged | sending | placed | failed | killed
)"""


class DhanError(RuntimeError):
    """A dhanhq call returned status != success (the SDK never raises on HTTP errors)."""


class Instrument(TypedDict):
    security_id: str
    tick: float


class PlaceResult(TypedDict):
    mode: str
    status: str
    response: dict[str, Any]


Setup = dict[str, Any]  # a watchlist row plus Dhan "sid"/"tick" (see with_ids)
OrderKwargs = dict[str, str | int | float]


# ---------- pure ----------


def parse_scrip_master(df: pd.DataFrame) -> dict[str, Instrument]:
    """Dhan compact scrip master -> {NSE symbol: {"security_id": str, "tick": rupees}}.
    SEM_TICK_SIZE is in paise (RELIANCE 10.0 = Rs 0.10; inferred from the live CSV)."""
    eq = df[
        (df["SEM_EXM_EXCH_ID"] == "NSE")
        & (df["SEM_INSTRUMENT_NAME"] == "EQUITY")
        & df["SEM_SERIES"].isin(["EQ", "BE"])
    ]
    eq = eq.sort_values("SEM_SERIES")  # BE < EQ: EQ written last, so it wins
    return {
        sym: {"security_id": str(int(sid)), "tick": float(tick) / 100 or 0.05}
        for sym, sid, tick in zip(
            eq["SEM_TRADING_SYMBOL"], eq["SEM_SMST_SECURITY_ID"], eq["SEM_TICK_SIZE"], strict=True
        )
    }


def bars_from_response(resp: Mapping[str, Any]) -> pd.DataFrame:
    """intraday_minute_data response -> bars with IST `date`, as entries.strong_start expects."""
    if resp.get("status") != "success":
        raise DhanError(resp.get("remarks"))
    d: Mapping[str, Any] = resp.get("data") or {}
    cols = ["open", "high", "low", "close", "volume"]
    df = pd.DataFrame({c: d.get(c, []) for c in cols})
    timestamps: list[int] = d.get("timestamp", [])
    df.insert(0, "date", pd.to_datetime(timestamps, unit="s", utc=True).tz_convert("Asia/Kolkata"))
    return df


def super_order_kwargs(
    r: Mapping[str, Any],
    security_id: str,
    tick: float,
    risk: float,
    trail_r: float = 1.0,
    max_notional: float = MAX_NOTIONAL,
) -> OrderKwargs:
    """Super Order for a long setup: LIMIT buy at entry, target, stop, trailing jump = trail_r x
    risk/share.
    qty sized so (entry - stop) x qty <= risk rupees and entry x qty <= max_notional.
    Raises ValueError if not placeable."""
    if r["side"] != "long":
        raise ValueError("only long setups (CNC cannot short)")
    per_share: float = r["entry"] - r["stop"]
    if per_share <= 0 or r["target"] <= r["entry"]:
        raise ValueError("levels must be stop < entry < target")
    if per_share < MIN_SL_PCT * r["entry"]:
        raise ValueError(f"stop {per_share:.2f} below entry is under {MIN_SL_PCT:.1%}")
    qty = min(int(risk // per_share), int(max_notional // r["entry"]))
    if qty < 1:
        raise ValueError(f"risk {risk} < one share's risk {per_share:.2f}")
    return {
        "security_id": str(security_id),
        "exchange_segment": NSE_EQ,
        "transaction_type": BUY,
        "quantity": qty,
        "order_type": LIMIT,  # never MARKET: SEBI algo rules turn API market orders into MPP
        "product_type": CNC,  # UNVERIFIED: Super Order accepting CNC (Dhan examples use INTRADAY)
        "price": float(core.round_tick(r["entry"], tick)),
        "targetPrice": float(core.round_tick(r["target"], tick)),
        "stopLossPrice": float(core.round_tick(r["stop"], tick)),
        "trailingJump": float(core.round_tick(trail_r * per_share, tick)) if trail_r else 0.0,
        "tag": f"{TAG}{r['id']}",  # UNVERIFIED: correlationId length/charset limits
    }


def entry_gate(ltp: float | None, entry: float) -> str | None:
    """A LIMIT buy at entry with LTP below it fills at once, before the breakout. None = ok."""
    if ltp is None:
        return "ltp unknown"
    if ltp < entry:
        return f"ltp {ltp} below entry {entry}: limit would fill before the breakout"
    return None


def is_live(live_flag: bool) -> bool:
    """Both gates: CLI --live AND env DHAN_LIVE=1."""
    return bool(live_flag) and os.environ.get("DHAN_LIVE") == "1"


def status_from_super(o: Mapping[str, Any]) -> str | None:
    """Super Order book row -> watchlist status, or None if nothing changed.
    UNVERIFIED: field names orderStatus / legDetails[].legName / legDetails[].orderStatus."""
    leg_details: list[dict[str, Any]] = o.get("legDetails") or []
    legs = {leg.get("legName"): leg.get("orderStatus") for leg in leg_details}
    if legs.get("TARGET_LEG") == "TRADED":
        return "target"
    if legs.get("STOP_LOSS_LEG") == "TRADED":
        return "stopped"
    entry = o.get("orderStatus")
    if entry in ("TRADED", "PART_TRADED"):
        return "triggered"
    if entry in ("REJECTED", "CANCELLED", "EXPIRED"):
        return "cancelled"
    return None


def setup_id_from_tag(tag: str | None) -> int | None:
    return (
        int(tag[len(TAG) :]) if tag and tag.startswith(TAG) and tag[len(TAG) :].isdigit() else None
    )


# ---------- order log + placement ----------


def orders_db(path: str | Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(str(path or ORDERS_DB))
    con.row_factory = sqlite3.Row
    con.execute(ORDERS_SCHEMA)
    return con


def already_sent(log: sqlite3.Connection, setup_id: int, mode: str) -> bool:
    return (
        log.execute(
            # a failed live send may still have reached Dhan: only a KILL skip can be retried
            "select 1 from orders where setup_id=? and mode=? and status!='killed'",
            (setup_id, mode),
        ).fetchone()
        is not None
    )


def place(
    log: sqlite3.Connection,
    setup_id: int,
    symbol: str,
    kwargs: Mapping[str, object],
    live_flag: bool = False,
    dh: Any = None,
) -> PlaceResult:
    """Paper unless is_live(): log only, never touch the order API. A live send is logged as
    'sending' before the call, so a crash mid-call still blocks a duplicate on the next run."""
    mode = "live" if is_live(live_flag) else "paper"
    resp: dict[str, Any]
    if mode == "paper":
        resp, status = {"status": "paper"}, "logged"
    elif KILL.exists():
        resp, status = {"status": "killed", "remarks": str(KILL)}, "killed"
    else:
        resp, status = {}, "sending"
    cur = log.execute(
        "insert into orders(ts,setup_id,symbol,mode,payload,response,status) values(?,?,?,?,?,?,?)",
        (
            dt.datetime.now().isoformat(timespec="seconds"),
            setup_id,
            symbol,
            mode,
            json.dumps(kwargs),
            json.dumps(resp, default=str),
            status,
        ),
    )
    log.commit()
    if status == "sending":
        resp = dh.place_super_order(**kwargs)
        status = "placed" if resp.get("status") == "success" else "failed"
        log.execute(
            "update orders set response=?, status=? where id=?",
            (json.dumps(resp, default=str), status, cur.lastrowid),
        )
        log.commit()
    return {"mode": mode, "status": status, "response": resp}


# ---------- I/O ----------


def _creds() -> tuple[str, str]:
    missing = [k for k in ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN") if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"Set {', '.join(missing)} in your shell profile")
    return os.environ["DHAN_CLIENT_ID"], os.environ["DHAN_ACCESS_TOKEN"]


def has_creds() -> bool:
    return all(os.environ.get(k) for k in ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"))


def client() -> tuple["dhanhq", "DhanContext"]:
    """(dhanhq client, DhanContext). Types: typings/dhanhq."""
    try:
        from dhanhq import DhanContext, dhanhq
    except SyntaxError as e:  # 2.2.0 uses `match`; Python 3.9 cannot even parse it
        raise SystemExit("dhanhq 2.2.0 needs Python >= 3.10; rebuild .venv with python3.11") from e

    ctx = DhanContext(*_creds())
    return dhanhq(ctx), ctx


def instruments() -> dict[str, Instrument]:
    """Public scrip master (~27 MB), parsed in memory; nothing written to disk."""
    r = requests.get(SCRIP_URL, timeout=120)
    r.raise_for_status()
    cols = [
        "SEM_EXM_EXCH_ID",
        "SEM_INSTRUMENT_NAME",
        "SEM_SERIES",
        "SEM_TRADING_SYMBOL",
        "SEM_SMST_SECURITY_ID",
        "SEM_TICK_SIZE",
    ]
    return parse_scrip_master(pd.read_csv(io.BytesIO(r.content), usecols=cols, low_memory=False))


def with_ids(insts: Mapping[str, Instrument], rows: Sequence[sqlite3.Row]) -> list[Setup]:
    """Attach Dhan security id + tick by symbol (store.token is the Kite token; left untouched)."""
    out: list[Setup] = []
    for r in rows:
        inst = insts.get(r["symbol"])
        if inst:
            out.append({**dict(r), "sid": inst["security_id"], "tick": inst["tick"]})
    missing = sorted({r["symbol"] for r in rows} - {r["symbol"] for r in out})
    if missing:
        print(f"no Dhan instrument for: {missing}")
    return out


def intraday(dh: Any, security_id: str, minutes: int, days: int = 20) -> pd.DataFrame:
    now = dt.datetime.now()
    resp = dh.intraday_minute_data(
        security_id,
        NSE_EQ,
        "EQUITY",
        (now - dt.timedelta(days=days)).strftime(
            "%Y-%m-%d 09:15:00"
        ),  # format as in Dhan's skill example
        now.strftime("%Y-%m-%d %H:%M:%S"),
        interval=minutes,
    )
    return bars_from_response(resp)


def ltps(dh: Any, security_ids: Iterable[str]) -> dict[str, float]:
    """{security_id str: ltp}. UNVERIFIED: response shape data[NSE_EQ][sid]["last_price"]
    (from Dhan's skill)."""
    resp: dict[str, Any] = dh.ticker_data({NSE_EQ: [int(s) for s in security_ids]})
    if resp.get("status") != "success":
        raise DhanError(resp.get("remarks"))
    data: dict[str, Any] = resp.get("data") or {}
    seg: dict[Any, Any] = data.get("data", data).get(NSE_EQ, {})
    return {str(k): float(v["last_price"]) for k, v in seg.items()}


def run_strong_start(or_minutes: int = 5) -> None:
    """Run after the opening-range candle closes (09:20 for 5-min, 09:30 for 15-min), before
    `watch`.
    Strong start -> move setup to opening-range levels; weak start -> mark it skipped."""
    import entries

    dh, _ = client()
    con = store.connect()
    today = dt.date.today()
    lines: list[str] = []
    for r in with_ids(instruments(), store.active(con, today.isoformat())):
        if r["side"] != "long" or r["status"] != "pending":
            continue
        try:
            bars = intraday(dh, r["sid"], or_minutes)
        except DhanError as e:  # one bad symbol must not abort the rest
            print(f"skip {r['symbol']}: {e}")
            continue
        finally:
            time.sleep(HIST_SLEEP)
        if bars.empty:
            continue
        sig = entries.strong_start(bars, tick=r["tick"], adr=entries.daily_range(bars))
        if sig["ok"]:
            target = entries.retarget(
                sig["entry"], sig["stop"], r["entry"], r["stop"], r["target"], r["tick"]
            )
            store.update_levels(
                con,
                r["id"],
                sig["entry"],
                sig["stop"],
                target,
                f"strong start gap {sig['gap']:.1%} rvol {sig['rvol']:.1f}",
            )
            lines.append(
                f"STRONG {r['symbol']}  E {sig['entry']} SL {sig['stop']} T {target} "
                f"({sig['sl_pct']:.1%} risk)"
            )
        else:
            store.set_status(con, r["id"], "skipped")
            lines.append(f"skip {r['symbol']}: {sig['reason']}")
    notify.send(f"Strong start {today} ({or_minutes}-min OR, Dhan)\n" + "\n".join(lines))


def run_watch(until: dt.time = dt.time(15, 31)) -> None:
    con = store.connect()
    today = dt.date.today().isoformat()
    rows = store.active(con, today)
    if not rows:
        print("Nothing to watch.")
        return
    _, ctx = client()
    from dhanhq.marketfeed import MarketFeed

    by_sid: dict[int, list[Setup]] = {}
    for r in with_ids(instruments(), rows):
        by_sid.setdefault(int(r["sid"]), []).append(r)

    def on_message(_feed: Any, msg: Any) -> None:
        if not msg or msg.get("type") != "Ticker Data":
            return
        price = float(msg["LTP"])
        for r, event in core.advance(by_sid.get(int(msg["security_id"]), []), price):
            store.set_status(con, r["id"], r["status"])
            notify.alert(event, r, price)

    def on_error(_feed: Any, err: Any) -> None:
        print(f"feed error: {err!r}")

    feed = MarketFeed(
        ctx,
        [(MarketFeed.NSE, str(s), MarketFeed.Ticker) for s in by_sid],
        version="v2",
        on_message=on_message,
        on_error=on_error,
    )
    feed.start()  # daemon thread; SDK reconnects inside its loop
    print(f"Watching {sum(map(len, by_sid.values()))} setups on {len(by_sid)} symbols (Dhan feed)")
    try:
        while dt.datetime.now().time() < until:
            time.sleep(5)
    finally:
        feed.close_connection()
        print("Watcher stopped.")


def strong_start_rows(con: sqlite3.Connection, today: str) -> list[sqlite3.Row]:
    return [r for r in store.active(con, today) if (r["note"] or "").startswith("strong start")]


def run_order(
    risk: float,
    trail_r: float = 1.0,
    live: bool = False,
    con: sqlite3.Connection | None = None,
    log: sqlite3.Connection | None = None,
    today: str | None = None,
    insts: Mapping[str, Instrument] | None = None,
) -> list[str]:
    """Super Orders for today's strong-start setups. Paper unless DHAN_LIVE=1 and --live."""
    con = con or store.connect()
    log = log or orders_db()
    today = today or dt.date.today().isoformat()
    mode = "live" if is_live(live) else "paper"
    if live and mode == "paper":
        print("--live ignored: DHAN_LIVE=1 not set -> paper")
    rows = with_ids(insts or instruments(), strong_start_rows(con, today))
    dh = client()[0] if (mode == "live" or has_creds()) else None
    prices = ltps(dh, [r["sid"] for r in rows]) if dh and rows else {}
    lines: list[str] = []
    for r in rows:
        if already_sent(log, r["id"], mode):
            lines.append(f"dup {r['symbol']}: already {mode}-ordered")
            continue
        gate = entry_gate(prices.get(r["sid"]), r["entry"])
        if gate and (mode == "live" or gate != "ltp unknown"):
            lines.append(f"hold {r['symbol']}: {gate}")
            continue
        try:
            kw = super_order_kwargs(r, r["sid"], r["tick"], risk, trail_r)
        except ValueError as e:
            lines.append(f"skip {r['symbol']}: {e}")
            continue
        res = place(log, r["id"], r["symbol"], kw, live_flag=live, dh=dh)
        lines.append(
            f"{res['mode'].upper()} {res['status']} {r['symbol']} x{kw['quantity']} "
            f"E {kw['price']} SL {kw['stopLossPrice']} T {kw['targetPrice']} "
            f"trail {kw['trailingJump']}" + (" (ltp unchecked)" if gate else "")
        )
        if mode == "live":
            time.sleep(ORDER_SLEEP)
    msg = f"Dhan orders {today} [{mode}]: {len(rows)} strong-start setups\n" + "\n".join(lines)
    print(msg)
    notify.send(msg)
    return lines


def sync(con: sqlite3.Connection | None = None) -> None:
    """Super Order book -> watchlist statuses; print open positions."""
    dh, _ = client()
    con = con or store.connect()
    resp: dict[str, Any] = dh.get_super_order_list()
    if resp.get("status") != "success":
        raise DhanError(resp.get("remarks"))
    orders: list[dict[str, Any]] = resp.get("data") or []
    for o in orders:
        sid, status = setup_id_from_tag(o.get("correlationId")), status_from_super(o)
        if sid and status:
            store.set_status(con, sid, status)
            print(f"setup {sid} {o.get('tradingSymbol')}: {status}")
    pos: dict[str, Any] = dh.get_positions()
    if pos.get("status") != "success":
        raise DhanError(pos.get("remarks"))
    positions: list[dict[str, Any]] = pos.get("data") or []
    for p in positions:
        if p.get("netQty"):
            print(
                f"position {p.get('tradingSymbol')} {p.get('positionType')} qty {p.get('netQty')}"
            )
