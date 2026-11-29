"""Live manager: Dhan back-sync + end-of-day stop management. Spec: specs/live/manager.md.

    uv run python bot.py live-sync                 # every 5 min in market hours, and at EOD
    uv run python bot.py live-manage [--live]      # once after EOD bars (~16:30 IST)
    uv run python bot.py adopt SYMBOL --stop 2330  # set the R anchor of a manual buy

PAPER unless env DHAN_LIVE=1 AND --live (dhan_io.is_live). Paper logs every intended GTT change
to live.db and Telegram and never calls the order API. Only SELL orders exist here; a stop only
moves up; a human edit in Dhan turns the position to `override` and the manager only alerts.
"""

import datetime as dt
import json
import os
import sqlite3
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple, TypedDict, cast

import backtest as bt
import core
import dhan_io
import nse_eod
import pandas as pd
import requests

DB = Path(__file__).with_name("live.db")
KILL = dhan_io.KILL  # touch it to stop every send at once
PLAN = "confirm_partial"  # the only exit mode with positive net R in the 2026-11-28 rerun
MAX_DEFAULT_SL = 0.08  # manual buy with no stop given: fill-day low, but at most 8% below avg
LIMIT_BUFFER = 0.005  # stop-limit price this far under the trigger
MAX_SENDS = 20  # per run; more means something is wrong
WORKING = ("PENDING", "TRANSIT", "PART_TRADED")  # UNVERIFIED order book statuses
GTT_DONE = ("TRADED", "TRIGGERED", "CANCELLED", "EXPIRED", "REJECTED")  # UNVERIFIED GTT statuses
BASE = "https://api.dhan.co/v2"  # = dhanhq.dhan_http.DhanHTTP.API_BASE_URL (2.2.0)

# Dhan response field names. UNVERIFIED: docs site is JS-only and the account had no rows on
# 2026-11-29 (probe: keys of empty lists). Kept here so the first real snapshot fixes one place.
F = {
    "sym": "tradingSymbol",
    "sid": "securityId",
    "hold_qty": "totalQty",
    "hold_avg": "avgCostPrice",
    "net_qty": "netQty",
    "product": "productType",
    "seg": "exchangeSegment",
    "trade_id": "exchangeTradeId",
    "order_id": "orderId",
    "side": "transactionType",
    "fill_qty": "tradedQuantity",
    "fill_px": "tradedPrice",
    "fill_ts": "exchangeTime",
    "tag": "correlationId",
    "status": "orderStatus",
    "trigger": "triggerPrice",
    "qty": "quantity",
}

SCHEMA = (
    """create table if not exists positions(
      id integer primary key, symbol text not null, security_id text not null,
      source text not null, state text not null, plan text not null default 'confirm_partial',
      opened text not null, qty integer not null, avg_price real not null,
      init_stop real, stop real, half_done integer not null default 0,
      gtt_id text, gtt_last_set text, closed text, exit_avg real, r_realised real)""",
    # one open row per symbol; a closed one may share its open date (same-day re-entry)
    "create unique index if not exists one_open on positions(symbol) where state != 'closed'",
    """create table if not exists fills(
      trade_id text primary key, order_id text, symbol text, security_id text, side text,
      qty integer, price real, ts text, tag text)""",
    """create table if not exists actions(
      id integer primary key, ts text, position_id integer, kind text, mode text,
      payload text, response text, status text)""",
)


class Position(TypedDict):
    id: int
    symbol: str
    security_id: str
    source: str  # bot | manual
    state: str  # unmanaged | managed | override | closed
    plan: str
    opened: str
    qty: int
    avg_price: float
    init_stop: float | None
    stop: float | None
    half_done: int
    gtt_id: str | None
    gtt_last_set: str | None
    closed: str | None
    exit_avg: float | None
    r_realised: float | None


class Desired(TypedDict):
    stop: float
    half_done: bool
    exit_why: str | None  # the plan says the position should already be out (alert only)


class Action(TypedDict):
    kind: str  # place_gtt | modify_gtt | alert
    position_id: int
    payload: dict[str, Any]


class Fill(NamedTuple):
    trade_id: str
    order_id: str
    symbol: str
    security_id: str
    side: str
    qty: int
    price: float
    ts: str
    tag: str


# ---------- store ----------


def connect(path: str | Path = DB) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode=wal")
    old = con.execute("select sql from sqlite_master where name='positions'").fetchone()
    if old and "unique(symbol, opened)" in old[0]:  # pre-2026-11-29 schema: drop that constraint
        con.executescript(
            "alter table positions rename to positions_old;"
            + SCHEMA[0]
            + ";insert into positions select * from positions_old; drop table positions_old;"
        )
    for sql in SCHEMA:
        con.execute(sql)
    return con


def insert_position(con: sqlite3.Connection, row: Mapping[str, Any]) -> int:
    cols = ", ".join(row)
    cur = con.execute(
        f"insert into positions({cols}) values({', '.join('?' * len(row))})", tuple(row.values())
    )
    return int(cur.lastrowid or 0)


def update(con: sqlite3.Connection, pid: int, **kw: Any) -> None:
    con.execute(
        f"update positions set {', '.join(f'{k}=?' for k in kw)} where id=?", (*kw.values(), pid)
    )


def position(con: sqlite3.Connection, pid: int) -> Position:
    return Position(**dict(con.execute("select * from positions where id=?", (pid,)).fetchone()))


def open_positions(con: sqlite3.Connection) -> list[Position]:
    rows = con.execute("select * from positions where state != 'closed' order by id").fetchall()
    return [Position(**dict(r)) for r in rows]


# ---------- back-sync ----------


def held_avg(holdings: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """{symbol: Dhan's average cost} for delivered holdings."""
    return {str(h[F["sym"]]): float(h.get(F["hold_avg"]) or 0) for h in holdings}


def held_qty(
    holdings: Sequence[Mapping[str, Any]],
    positions: Sequence[Mapping[str, Any]],
) -> dict[str, tuple[int, str]]:
    """{symbol: (qty, security id)}: delivered holdings + today's NSE CNC net. MIS/F&O ignored."""
    out: dict[str, tuple[int, str]] = {}
    for h in holdings:
        q = int(h.get(F["hold_qty"]) or 0)
        if q:
            out[str(h[F["sym"]])] = (q, str(h[F["sid"]]))
    for p in positions:
        if p.get(F["product"]) != "CNC" or p.get(F["seg"]) != dhan_io.NSE_EQ:
            continue
        sym, q = str(p[F["sym"]]), int(p.get(F["net_qty"]) or 0)
        prev = out.get(sym, (0, str(p[F["sid"]])))
        out[sym] = (prev[0] + q, prev[1])
    return {s: v for s, v in out.items() if v[0] > 0}


def parse_trades(rows: Sequence[Mapping[str, Any]]) -> list[Fill]:
    return [
        Fill(
            str(r[F["trade_id"]]),
            str(r.get(F["order_id"], "")),
            str(r[F["sym"]]),
            str(r.get(F["sid"], "")),
            str(r[F["side"]]).upper(),
            int(r[F["fill_qty"]]),
            float(r[F["fill_px"]]),
            str(r.get(F["fill_ts"], "")),
            str(r.get(F["tag"]) or ""),
        )
        for r in rows
    ]


def reconcile(
    con: sqlite3.Connection,
    held: Mapping[str, tuple[int, str]],
    fills: Sequence[Fill],
    today: str,
    avgs: Mapping[str, float] | None = None,
) -> list[str]:
    """Fold Dhan state into `positions`. Returns alert lines. Never sends an order.
    One transaction: fills are marked seen only if every position update lands with them."""
    alerts: list[str] = []
    new = [
        f
        for f in fills
        if con.execute("insert or ignore into fills values(?,?,?,?,?,?,?,?,?)", f).rowcount
    ]
    by_sym = {p["symbol"]: p for p in open_positions(con)}
    for sym in sorted(set(held) | set(by_sym)):
        qty, sid = held.get(sym, (0, ""))
        p = by_sym.get(sym)
        buys = [f for f in new if f.symbol == sym and f.side == "BUY"]
        sells = [f for f in new if f.symbol == sym and f.side == "SELL"]
        if p is None:
            if not qty:
                continue
            bot = any(f.tag.startswith(dhan_io.TAG) for f in buys)
            avg = (
                sum(f.qty * f.price for f in buys) / sum(f.qty for f in buys)
                if buys
                else (avgs or {}).get(sym, 0.0)  # bought on an earlier day: Dhan's cost price
            )
            if avg <= 0:
                alerts.append(f"NEW {sym} x{qty}: no cost price from Dhan, override (by hand)")
            insert_position(
                con,
                {
                    "symbol": sym,
                    "security_id": sid or buys[0].security_id,
                    "source": "bot" if bot else "manual",
                    "state": "unmanaged" if avg > 0 else "override",
                    "opened": (buys[0].ts[:10] if buys else today),
                    "qty": qty,
                    "avg_price": round(avg, 4),
                },
            )
            if avg > 0:
                alerts.append(
                    f"NEW {sym} x{qty} @ {avg:.2f} ({'bot' if bot else 'manual'}): "
                    f"set a stop with `bot.py adopt {sym} --stop <price>`"
                )
            continue
        if qty == p["qty"]:
            continue
        sold = sum(f.qty for f in sells)
        if qty == 0 and (sold or p["state"] == "override"):  # out, whoever was managing it
            ex, n = _sold(con, p)
            risk = p["avg_price"] - (p["init_stop"] or p["avg_price"])
            r = (ex - p["avg_price"]) / risk if risk > 0 and n else None
            update(con, p["id"], qty=0, state="closed", closed=today, exit_avg=ex or None,
                   r_realised=r)  # fmt: skip
            alerts.append(f"CLOSED {sym} @ {ex:.2f}" + (f" = {r:+.2f}R" if r is not None else ""))
            continue
        if p["state"] == "override":
            continue
        if qty < p["qty"] and sold:
            px = sum(f.qty * f.price for f in sells) / sold
            update(con, p["id"], qty=qty, exit_avg=_sold(con, p)[0], half_done=1)
            alerts.append(f"PARTIAL {sym}: sold {sold} @ {px:.2f}, {qty} left")
        elif qty > p["qty"] and not buys and _bonus(p["qty"], qty):
            k = p["qty"] / qty  # 1:1 bonus -> 0.5: every price scales down by it
            update(
                con,
                p["id"],
                qty=qty,
                avg_price=p["avg_price"] * k,
                init_stop=(p["init_stop"] or 0) * k or None,
                stop=(p["stop"] or 0) * k or None,
            )
            alerts.append(f"BONUS/SPLIT {sym}: qty {p['qty']} -> {qty}, prices x{k:.4g}")
        elif qty > p["qty"] and buys:
            add = sum(f.qty * f.price for f in buys)
            avg = (p["qty"] * p["avg_price"] + add) / qty
            update(con, p["id"], qty=qty, avg_price=round(avg, 4), state="override")
            alerts.append(
                f"ADDED TO {sym}: now {qty} @ {avg:.2f}. Averaging is not in the plan: "
                "override, re-adopt to manage"
            )
        else:
            update(con, p["id"], state="override")
            alerts.append(f"OVERRIDE {sym}: qty {p['qty']} -> {qty} with no matching trade")
    con.commit()
    return alerts


def _sold(con: sqlite3.Connection, p: Position) -> tuple[float, int]:
    """Qty-weighted average of every SELL fill since the position opened, and the qty sold."""
    v, n = con.execute(
        "select coalesce(sum(qty * price), 0), coalesce(sum(qty), 0) from fills "
        "where symbol = ? and side = 'SELL' and ts >= ?",
        (p["symbol"], p["opened"]),
    ).fetchone()
    return (float(v) / int(n) if n else 0.0), int(n)


def _bonus(before: int, after: int) -> bool:
    return any(abs(before / after - k) <= 1e-6 for k in nse_eod.SPLIT_RATIOS)


class HttpReads:
    """Read-only Dhan REST (same base, headers and paths as dhanhq 2.2.0's DhanHTTP)."""

    def __init__(self, base: str = BASE, timeout: float = 15) -> None:
        self.base, self.timeout = base, timeout

    def get(self, path: str) -> list[dict[str, Any]]:
        hdr = {
            "access-token": os.environ.get("DHAN_ACCESS_TOKEN", ""),
            "client-id": os.environ.get("DHAN_CLIENT_ID", ""),
            "Accept": "application/json",
        }
        r = requests.get(self.base + path, headers=hdr, timeout=self.timeout)
        body: Any = r.json() if r.content else []
        if r.status_code >= 400:
            # DH-1111 on /holdings is what an account with no holdings returned (probe 2026-11-29)
            if path == "/holdings" and "DH-1111" in json.dumps(body):
                return []
            raise dhan_io.DhanError(str(body))
        return cast(
            list[dict[str, Any]], body if isinstance(body, list) else body.get("data") or []
        )


def sync(con: sqlite3.Connection, reads: HttpReads, today: str) -> list[str]:
    try:
        holdings = reads.get("/holdings")
        held = held_qty(holdings, reads.get("/positions"))
        fills = parse_trades(reads.get("/trades/"))
        gtts = reads.get("/forever/orders")
    except requests.RequestException as e:
        return [f"Dhan unreachable, positions unchanged: {type(e).__name__}"]
    except dhan_io.DhanError as e:
        return [f"Dhan refused a read, positions unchanged: {e}"]
    return reconcile(con, held, fills, today, held_avg(holdings)) + check_gtts(
        con, parse_gtts(gtts)
    )


def parse_gtts(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(g.get(F["order_id"])): {
            "symbol": str(g.get(F["sym"])),
            "trigger": float(g.get(F["trigger"]) or 0),
            "qty": int(g.get(F["qty"]) or 0),
            "status": str(g.get(F["status"])),
        }
        for g in rows
    }


def check_gtts(con: sqlite3.Connection, live_gtts: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """After reconcile: a GTT gone because its own leg sold shares frees the position for a new
    stop; any other difference from what we last set is a human edit (override)."""
    alerts: list[str] = []
    for p in open_positions(con):
        if p["state"] != "managed" or not p["gtt_id"]:
            continue
        g = live_gtts.get(p["gtt_id"])
        last_qty = int(json.loads(p["gtt_last_set"] or "{}").get("qty", 0))
        if (g is None or g["status"] in GTT_DONE) and p["qty"] < last_qty:
            update(con, p["id"], gtt_id=None, gtt_last_set=None)
            alerts.append(
                f"{p['symbol']}: GTT {p['gtt_id']} filled; new stop for {p['qty']} at EOD"
            )
            continue
        why = drift(p, live_gtts)
        if why:
            update(con, p["id"], state="override")
            alerts.append(f"OVERRIDE {p['symbol']}: {why}. Manager stopped; re-adopt to resume")
    con.commit()
    return alerts


def foreign_gtt_qty(
    con: sqlite3.Connection, live_gtts: Mapping[str, Mapping[str, Any]]
) -> dict[str, int]:
    """Active GTT sell qty per symbol that is not the GTT we track (a human's, or one left over
    from before a re-adopt). manage() treats it as a pending sell, so it never adds a second."""
    ours = {p["gtt_id"] for p in open_positions(con) if p["gtt_id"]}
    out: dict[str, int] = {}
    for gid, g in live_gtts.items():
        if gid not in ours and g["status"] not in GTT_DONE:
            out[g["symbol"]] = out.get(g["symbol"], 0) + int(g["qty"])
    return out


def drift(p: Position, live_gtts: Mapping[str, Mapping[str, Any]]) -> str | None:
    """None if the GTT at Dhan is what we last set; else why not (a human changed it)."""
    g = live_gtts.get(str(p["gtt_id"]))
    if g is None:
        return f"our GTT {p['gtt_id']} is gone while {p['qty']} shares are held"
    last = json.loads(p["gtt_last_set"] or "{}")
    if abs(float(g["trigger"]) - float(last.get("trigger", 0))) > 1e-6:
        return f"GTT trigger {g['trigger']} != {last.get('trigger')} we set"
    if int(g["qty"]) != int(last.get("qty", 0)):
        return f"GTT qty {g['qty']} != {last.get('qty')} we set"
    return None


# ---------- plan ----------


def desired(b: pd.DataFrame, px: float, init_stop: float) -> Desired:
    """Replay the backtested exit rules from the fill bar (row 0) through the last bar. Exits
    start the session after the fill, as for a buy at the close (backtest close_fill)."""
    o, h, lo, c = (b[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    risk = px - init_stop
    x = bt.run_exits(o, h, lo, c, 0, 1, px, init_stop, px + 3 * risk, risk, PLAN)
    return {
        "stop": float(x["stop"]),
        "half_done": x["half_px"] is not None,
        "exit_why": None if x["open"] else x["why"],
    }


def default_stop(p: Position, b: pd.DataFrame) -> float:
    """Fill-day low, at most MAX_DEFAULT_SL below the average price, and always below it: a buy
    filled at the day's low would otherwise get zero risk."""
    avg = p["avg_price"]
    floor = avg * (1 - MAX_DEFAULT_SL)
    day = b.loc[b["date"] == p["opened"], "low"]
    low = max(float(day.iloc[0]) if len(day) else floor, floor)
    return round(min(low, avg * (1 - dhan_io.MIN_SL_PCT)), 2)


def gtt_oco(p: Mapping[str, Any], stop: float, target: float, tick: float) -> dict[str, Any]:
    """Stop leg for all shares + target leg for half (UNVERIFIED: OCO legs with different qty)."""
    q = int(p["qty"])
    return {
        "security_id": str(p["security_id"]),
        "exchange_segment": dhan_io.NSE_EQ,
        "transaction_type": "SELL",
        "product_type": dhan_io.CNC,
        "order_type": "LIMIT",
        "quantity": q,
        "price": core.round_tick(stop * (1 - LIMIT_BUFFER), tick),
        "trigger_Price": core.round_tick(stop, tick),
        "order_flag": "OCO",
        "price1": core.round_tick(target, tick),
        "trigger_Price1": core.round_tick(target, tick),
        "quantity1": q // 2,
        "tag": f"live{p['id']}",
        "symbol": str(p["symbol"]),
    }


def gtt_single(p: Mapping[str, Any], stop: float, _target: float, tick: float) -> dict[str, Any]:
    return {
        "security_id": str(p["security_id"]),
        "exchange_segment": dhan_io.NSE_EQ,
        "transaction_type": "SELL",
        "product_type": dhan_io.CNC,
        "order_type": "LIMIT",
        "quantity": int(p["qty"]),
        "price": core.round_tick(stop * (1 - LIMIT_BUFFER), tick),
        "trigger_Price": core.round_tick(stop, tick),
        "order_flag": "SINGLE",
        "tag": f"live{p['id']}",
        "symbol": str(p["symbol"]),
    }


def gtt_modify(p: Mapping[str, Any], stop: float, _target: float, tick: float) -> dict[str, Any]:
    return {
        "order_id": str(p.get("gtt_id")),
        "order_flag": "SINGLE",
        "order_type": "LIMIT",
        "leg_name": "STOP_LOSS_LEG",
        "quantity": int(p["qty"]),
        "price": core.round_tick(stop * (1 - LIMIT_BUFFER), tick),
        "trigger_price": core.round_tick(stop, tick),
        "disclosed_quantity": 0,
        "validity": "DAY",
    }


def plan_actions(
    p: Position, want: Desired, last_close: float, pending_sell: int, tick: float = 0.05
) -> list[Action]:
    """What to change at Dhan for one managed position. Pure; send() does the I/O."""
    pid = p["id"]

    def alert(reason: str) -> list[Action]:
        return [{"kind": "alert", "position_id": pid, "payload": {"reason": reason}}]

    if pending_sell:  # a sell we did not place is working: anything we add could oversell
        return alert(f"oversell guard: {pending_sell} already pending against {p['qty']} held")
    if want["exit_why"]:
        return alert(f"plan exit ({want['exit_why']}): decide by hand; no market exits from API")
    live_stop = p["stop"] or 0.0
    stop = want["stop"]
    if stop >= last_close:
        return alert(f"stop {stop:.2f} >= last close {last_close:.2f}: not placed")
    if p["gtt_id"] is None:
        risk = p["avg_price"] - (p["init_stop"] or stop)
        build = gtt_single if want["half_done"] else gtt_oco
        pay = build(p, max(stop, live_stop), p["avg_price"] + bt.PARTIAL_R * risk, tick)
        return [{"kind": "place_gtt", "position_id": pid, "payload": pay}]
    gtt_qty = int(json.loads(p["gtt_last_set"] or "{}").get("qty", p["qty"]))
    if stop > live_stop + tick / 2 or gtt_qty != p["qty"]:  # ratchet up, or resize to held
        pay = gtt_modify(p, max(stop, live_stop), 0, tick)
        return [{"kind": "modify_gtt", "position_id": pid, "payload": pay}]
    return []


# ---------- send ----------


def send(con: sqlite3.Connection, dh: Any, actions: Sequence[Action], live_flag: bool) -> list[str]:
    """Log every action; call Dhan only when live. Returns one status per action."""
    n = sum(a["kind"] != "alert" for a in actions)
    if n > MAX_SENDS:
        raise RuntimeError(f"{n} order actions > MAX_SENDS {MAX_SENDS}: refusing the run")
    mode = "live" if dhan_io.is_live(live_flag) else "paper"
    out: list[str] = []
    for a in actions:
        resp: dict[str, Any] = {}
        if a["kind"] == "alert" or mode == "paper":
            status = "logged"
        elif KILL.exists():
            status = "skipped"
        else:
            call = dh.place_forever if a["kind"] == "place_gtt" else dh.modify_forever
            resp = dict(call(**a["payload"]))
            status = "sent" if resp.get("status") == "success" else "failed"
            if status == "sent":
                trig = a["payload"].get("trigger_Price", a["payload"].get("trigger_price"))
                last = json.dumps({"trigger": trig, "qty": a["payload"]["quantity"]})
                data: dict[str, Any] = resp.get("data") or {}
                gid = data.get(F["order_id"]) if a["kind"] == "place_gtt" else None
                update(
                    con,
                    a["position_id"],
                    stop=trig,
                    gtt_last_set=last,
                    **({"gtt_id": str(gid)} if gid else {}),
                )
            time.sleep(dhan_io.ORDER_SLEEP)
        if mode == "paper" and a["kind"] != "alert":  # paper tracks the stop it would have set
            trig = a["payload"].get("trigger_Price", a["payload"].get("trigger_price"))
            update(con, a["position_id"], stop=trig)
        con.execute(
            "insert into actions(ts,position_id,kind,mode,payload,response,status) "
            "values(?,?,?,?,?,?,?)",
            (
                dt.datetime.now().isoformat(timespec="seconds"),
                a["position_id"],
                a["kind"],
                mode,
                json.dumps(a["payload"]),
                json.dumps(resp, default=str),
                status,
            ),
        )
        out.append(status)
    con.commit()
    return out


# ---------- runs ----------


def pending_sells(orders: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Working SELL quantity per symbol in the order book (not GTTs: those are /forever)."""
    out: dict[str, int] = {}
    for o in orders:
        if str(o.get(F["side"])).upper() == "SELL" and o.get(F["status"]) in WORKING:
            out[str(o[F["sym"]])] = out.get(str(o[F["sym"]]), 0) + int(o.get(F["qty"]) or 0)
    return out


def raw_bars(eod: Any, symbol: str, since: str) -> pd.DataFrame:
    """Traded (unadjusted) daily bars from the fill date: the GTT lives in traded prices.
    shortcut: a split/bonus inside the window breaks the replay; manage() turns the position to
    override when nse_eod.split_like sees one, until bars are rescaled by the factor."""
    q = ("select date, open, high, low, close from eod where symbol = ? and date >= ? "
         "order by date")  # fmt: skip
    return eod.execute(q, [symbol, since]).df()


def adopt(con: sqlite3.Connection, symbol: str, stop: float) -> str:
    """Set the R anchor of an open position and hand it to the manager (also re-adopts an
    override: the next manage run re-places protection from the current plan)."""
    p = next((x for x in open_positions(con) if x["symbol"] == symbol.upper()), None)
    if p is None:
        raise SystemExit(f"no open position in {symbol} (run live-sync first)")
    if not 0 < stop < p["avg_price"]:
        raise SystemExit(f"stop {stop} must be below the average price {p['avg_price']}")
    update(con, p["id"], init_stop=stop, stop=stop, state="managed", gtt_id=None,
           gtt_last_set=None)  # fmt: skip
    con.commit()
    return f"{p['symbol']} managed: {p['qty']} @ {p['avg_price']:.2f}, stop {stop}"


def manage(con: sqlite3.Connection, eod: Any, live_flag: bool, today: str,
           dh: Any = None, pending: Mapping[str, int] | None = None) -> list[str]:  # fmt: skip
    """EOD: default stops for day-old manual buys, then replay the plan and act per position."""
    lines: list[str] = []
    acts: list[Action] = []
    for p in open_positions(con):
        b = raw_bars(eod, p["symbol"], p["opened"])
        if b.empty:
            lines.append(f"{p['symbol']}: no bars since {p['opened']}")
            continue
        if p["state"] == "unmanaged" and p["opened"] < today:
            stop = default_stop(p, b)
            update(con, p["id"], init_stop=stop, stop=stop, state="managed")
            lines.append(f"{p['symbol']}: no stop given, default {stop} (fill-day low, cap 8%)")
            p = position(con, p["id"])
        if p["state"] != "managed" or p["init_stop"] is None:
            lines.append(f"{p['symbol']}: {p['state']}, not managed")
            continue
        if p["init_stop"] >= p["avg_price"]:  # no risk unit: R and the OCO target are undefined
            update(con, p["id"], state="override")
            lines.append(f"{p['symbol']}: stop {p['init_stop']} >= avg {p['avg_price']}, override")
            continue
        if len(b) > 1 and nse_eod.split_like(b):
            update(con, p["id"], state="override")
            lines.append(f"{p['symbol']}: split/bonus inside the hold, override until re-adopted")
            continue
        want = desired(b, p["avg_price"], p["init_stop"])
        if want["half_done"] and not p["half_done"]:
            lines.append(f"{p['symbol']}: +{bt.PARTIAL_R:g}R reached, half should be sold")
        a = plan_actions(p, want, float(b["close"].iloc[-1]), (pending or {}).get(p["symbol"], 0))
        acts += a
        r = (float(b["close"].iloc[-1]) - p["avg_price"]) / (p["avg_price"] - p["init_stop"])
        lines.append(f"{p['symbol']} x{p['qty']} {r:+.2f}R  stop {p['stop']} -> {want['stop']:.2f}"
                     + "".join(f"  [{x['kind']}]" for x in a))  # fmt: skip
    status = send(con, dh, acts, live_flag)
    mode = "live" if dhan_io.is_live(live_flag) else "paper"
    for x, s in zip(acts, status, strict=True):
        if x["kind"] == "alert":
            lines.append(f"ALERT {x['payload']['reason']}")
        elif s != "logged":
            lines.append(f"{x['kind']} {s}")
    return [f"Live manager {today} [{mode}]: {len(open_positions(con))} open", *lines]
