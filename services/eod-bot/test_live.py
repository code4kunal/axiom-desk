"""Spec: specs/live/manager.md §8. The live manager must trade the backtested rules, only ever
raise a stop, never sell more than is held, yield to a human edit, and never call the order API
in paper mode."""

import random
import socket
import sqlite3
from pathlib import Path
from typing import Any

import backtest as bt
import live
import numpy as np
import pandas as pd
import pytest


def db() -> sqlite3.Connection:
    return live.connect(":memory:")


def bars(
    lows: list[float], highs: list[float] | None = None, start: str = "2026-11-02"
) -> pd.DataFrame:
    n = len(lows)
    hi = highs or [x + 4 for x in lows]
    d = pd.bdate_range(start, periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({"date": d, "open": [x + 1 for x in lows], "high": hi, "low": lows,
                         "close": [x + 2 for x in lows], "volume": [1e6] * n})  # fmt: skip


def managed(con: sqlite3.Connection, **kw: Any) -> live.Position:
    row: dict[str, Any] = {"symbol": "ABC", "security_id": "1", "source": "manual",
                           "state": "managed", "opened": "2026-11-02", "qty": 100,
                           "avg_price": 100.0, "init_stop": 95.0, "stop": 95.0} | kw  # fmt: skip
    pid = live.insert_position(con, row)
    return live.position(con, pid)


# 1. Same rules as the backtest: generated bar paths, every case enumerated.
def test_desired_matches_backtest_confirm_partial_on_generated_paths() -> None:
    rng = random.Random(11)
    cases = 0
    for _ in range(400):
        n = rng.randrange(30, 120)
        c = 100 * np.cumprod(1 + np.array([rng.gauss(0.002, 0.025) for _ in range(n)]))
        o = c * (1 + np.array([rng.gauss(0, 0.008) for _ in range(n)]))
        h = np.maximum(o, c) * (1 + np.abs([rng.gauss(0, 0.01) for _ in range(n)]))
        lo = np.minimum(o, c) * (1 - np.abs([rng.gauss(0, 0.01) for _ in range(n)]))
        t = rng.randrange(1, n // 3)
        entry, stop = float(c[t]), float(c[t] * (1 - rng.uniform(0.02, 0.1)))
        tr = bt.simulate(o, h, lo, c, t, entry, stop, entry + 3 * (entry - stop),
                         mode="confirm_partial", close_fill=t + 1)  # fmt: skip
        if tr is None:
            continue
        f = tr["fill_i"]
        frame = pd.DataFrame({"date": [f"d{i:04d}" for i in range(f, n)], "open": o[f:],
                              "high": h[f:], "low": lo[f:], "close": c[f:]})  # fmt: skip
        want = live.desired(frame, tr["entry"], tr["stop"])
        assert want["exit_why"] == (None if tr["open"] else tr["why"].split("rest: ")[-1])
        assert want["half_done"] == tr["why"].startswith("half at")
        cases += 1
    assert cases > 300


# 2. Ratchet
def test_stop_never_moves_down() -> None:
    con = db()
    p = managed(con, stop=104.0, gtt_id="G1")
    acts = live.plan_actions(p, {"stop": 101.0, "half_done": False, "exit_why": None},
                             last_close=110.0, pending_sell=0)  # fmt: skip
    assert [a["kind"] for a in acts] == []


def test_stop_above_last_close_is_refused() -> None:
    con = db()
    p = managed(con, stop=95.0, gtt_id="G1")
    acts = live.plan_actions(p, {"stop": 111.0, "half_done": False, "exit_why": None},
                             last_close=110.0, pending_sell=0)  # fmt: skip
    assert [a["kind"] for a in acts] == ["alert"]


# 3. Oversell
def test_sell_quantity_never_exceeds_held_minus_pending() -> None:
    con = db()
    p = managed(con)
    acts = live.plan_actions(p, {"stop": 95.0, "half_done": False, "exit_why": None},
                             last_close=101.0, pending_sell=50)  # fmt: skip
    assert all(a["kind"] == "alert" for a in acts) and "oversell" in acts[0]["payload"]["reason"]


def test_every_order_payload_is_a_sell() -> None:
    p = {"security_id": "1", "symbol": "ABC", "qty": 100, "id": 7}
    builders = [n for n in dir(live) if n.startswith("gtt_")]
    assert builders  # enumerated from the module, not a hand list
    for name in builders:
        payload = getattr(live, name)(p, 95.0, 110.0, 0.05)
        assert payload.get("transaction_type", "SELL") == "SELL", name


# 4. Human override
def test_gtt_changed_outside_the_manager_is_an_override() -> None:
    con = db()
    p = managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')
    drift = live.drift(p, {"G1": {"trigger": 93.0, "qty": 100, "status": "PENDING"}})
    assert drift and "93" in drift


def test_gtt_cancelled_outside_while_held_is_an_override() -> None:
    con = db()
    p = managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')
    assert live.drift(p, {}) is not None


# 5. Adoption
def test_manual_buy_is_unmanaged_then_gets_default_stop() -> None:
    con = db()
    fills = [live.Fill(trade_id="T1", order_id="O1", symbol="ABC", security_id="1", side="BUY",
                       qty=100, price=100.0, ts="2026-11-02 10:00:00", tag="")]  # fmt: skip
    live.reconcile(con, {"ABC": (100, "1")}, fills, "2026-11-02")
    p = live.open_positions(con)[0]
    assert (p["state"], p["source"], p["avg_price"]) == ("unmanaged", "manual", 100.0)
    b = bars([97.0, 99.0])  # fill-day low 97 = 3% below avg
    assert live.default_stop(p, b) == 97.0
    assert live.default_stop(p, bars([80.0, 99.0])) == 92.0  # capped at 8%


def test_bot_order_tag_adopts_as_bot() -> None:
    con = db()
    fills = [live.Fill(trade_id="T1", order_id="O1", symbol="ABC", security_id="1", side="BUY",
                       qty=10, price=50.0, ts="2026-11-02 10:00:00", tag="swing42")]  # fmt: skip
    live.reconcile(con, {"ABC": (10, "1")}, fills, "2026-11-02")
    assert live.open_positions(con)[0]["source"] == "bot"


def test_full_sell_closes_with_realised_r() -> None:
    con = db()
    managed(con)
    sell = live.Fill(trade_id="T9", order_id="O9", symbol="ABC", security_id="1", side="SELL",
                     qty=100, price=110.0, ts="2026-11-10 10:00:00", tag="")  # fmt: skip
    live.reconcile(con, {}, [sell], "2026-11-10")
    p = live.position(con, 1)
    assert p["state"] == "closed" and p["r_realised"] == pytest.approx(2.0)


# 6. Bonus
def test_one_to_one_bonus_halves_stop_and_avg() -> None:
    con = db()
    managed(con)
    live.reconcile(con, {"ABC": (200, "1")}, [], "2026-11-10")
    p = live.position(con, 1)
    assert (p["qty"], p["avg_price"], p["stop"], p["state"]) == (200, 50.0, 47.5, "managed")


def test_unexplained_quantity_change_is_an_override() -> None:
    con = db()
    managed(con)
    live.reconcile(con, {"ABC": (137, "1")}, [], "2026-11-10")
    assert live.position(con, 1)["state"] == "override"


# 7. Paper never calls the order API
class NoOrders:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"order API called in paper mode: {name}")


def test_paper_mode_never_touches_the_order_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DHAN_LIVE", raising=False)
    con = db()
    p = managed(con)
    acts = live.plan_actions(p, {"stop": 98.0, "half_done": False, "exit_why": None},
                             last_close=105.0, pending_sell=0)  # fmt: skip
    out = live.send(con, NoOrders(), acts, live_flag=True)
    assert out and all(s == "logged" for s in out)
    assert con.execute("select count(*) from actions where mode='paper'").fetchone()[0] == len(acts)


# 8. Live gates
def test_kill_file_blocks_sends(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DHAN_LIVE", "1")
    kill = tmp_path / "KILL"
    kill.write_text("")
    monkeypatch.setattr(live, "KILL", kill)
    con = db()
    p = managed(con)
    acts = live.plan_actions(p, {"stop": 98.0, "half_done": False, "exit_why": None},
                             last_close=105.0, pending_sell=0)  # fmt: skip
    assert live.send(con, NoOrders(), acts, live_flag=True) == ["skipped"] * len(acts)


def test_too_many_sends_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DHAN_LIVE", raising=False)
    con = db()
    one: live.Action = {"kind": "modify_gtt", "position_id": 1, "payload": {}}
    acts = [one] * (live.MAX_SENDS + 1)
    with pytest.raises(RuntimeError, match="MAX_SENDS"):
        live.send(con, NoOrders(), acts, live_flag=False)


# 9. Real I/O failure: a closed local port, not a mocked exception
def test_sync_survives_an_unreachable_api_and_keeps_positions() -> None:
    con = db()
    managed(con)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens here now
    alerts = live.sync(con, live.HttpReads(f"http://127.0.0.1:{port}"), "2026-11-10")
    assert alerts and "unreachable" in alerts[0]
    assert live.position(con, 1)["qty"] == 100


def test_manage_defaults_a_stop_and_logs_a_paper_gtt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DHAN_LIVE", raising=False)
    import duckdb

    eod = duckdb.connect()
    eod.execute("create table eod(date text, symbol text, open double, high double, low double, "
                "close double)")  # fmt: skip
    for d, lo in (("2026-11-02", 97.0), ("2026-11-03", 99.0), ("2026-11-04", 101.0)):
        eod.execute("insert into eod values(?, 'ABC', ?, ?, ?, ?)", [d, lo + 1, lo + 4, lo, lo + 2])
    con = db()
    managed(con, state="unmanaged", init_stop=None, stop=None)
    out = live.manage(con, eod, live_flag=True, today="2026-11-04", dh=NoOrders())
    p = live.position(con, 1)
    assert (p["state"], p["init_stop"]) == ("managed", 97.0)
    row = con.execute("select kind, mode, status from actions").fetchone()
    assert tuple(row) == ("place_gtt", "paper", "logged")
    assert any("default 97.0" in line for line in out)


def test_pending_sells_counts_working_sell_orders_only() -> None:
    def row(side: str, status: str, qty: int) -> dict[str, object]:
        return {
            "tradingSymbol": "ABC",
            "transactionType": side,
            "orderStatus": status,
            "quantity": qty,
        }

    rows = [row("SELL", "PENDING", 40), row("SELL", "TRADED", 60), row("BUY", "PENDING", 5)]
    assert live.pending_sells(rows) == {"ABC": 40}


# 10. Review fixes (cc9e36d review, 2026-11-29)
def sell(qty: int, px: float, tid: str, day: str = "2026-11-10") -> live.Fill:
    return live.Fill(trade_id=tid, order_id="O" + tid, symbol="ABC", security_id="1", side="SELL",
                     qty=qty, price=px, ts=f"{day} 10:00:00", tag="")  # fmt: skip


def test_half_exit_by_the_oco_frees_the_rest_for_a_single_stop() -> None:
    con = db()
    p = managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')
    live.reconcile(con, {"ABC": (50, "1")}, [sell(50, 110.0, "T1")], "2026-11-10")
    live.check_gtts(con, {})  # the OCO was used up by the target leg
    q = live.position(con, p["id"])
    assert (q["state"], q["gtt_id"], q["half_done"]) == ("managed", None, 1)
    acts = live.plan_actions(q, {"stop": 100.0, "half_done": True, "exit_why": None},
                             last_close=112.0, pending_sell=0)  # fmt: skip
    assert [a["kind"] for a in acts] == ["place_gtt"]
    assert (acts[0]["payload"]["order_flag"], acts[0]["payload"]["quantity"]) == ("SINGLE", 50)


def test_gtt_gone_with_no_sell_is_still_an_override() -> None:
    con = db()
    p = managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')
    assert live.check_gtts(con, {}) and live.position(con, p["id"])["state"] == "override"


def test_gtt_is_resized_when_shares_were_sold_by_hand() -> None:
    con = db()
    p = managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')
    live.reconcile(con, {"ABC": (50, "1")}, [sell(50, 104.0, "T1")], "2026-11-10")
    acts = live.plan_actions(live.position(con, p["id"]),
                             {"stop": 95.0, "half_done": True, "exit_why": None},
                             last_close=103.0, pending_sell=0)  # fmt: skip
    assert [a["kind"] for a in acts] == ["modify_gtt"]
    assert (acts[0]["payload"]["quantity"], acts[0]["payload"]["trigger_price"]) == (50, 95.0)


def test_realised_r_is_quantity_weighted_over_every_sell() -> None:
    con = db()
    p = managed(con)
    live.reconcile(con, {"ABC": (70, "1")}, [sell(30, 110.0, "T1")], "2026-11-10")
    live.reconcile(con, {}, [sell(70, 95.0, "T2", "2026-11-11")], "2026-11-11")
    q = live.position(con, p["id"])
    assert q["state"] == "closed"
    assert q["exit_avg"] == pytest.approx(99.5)  # (30*110 + 70*95) / 100
    assert q["r_realised"] == pytest.approx(-0.1)  # (30*10 - 70*5) / (5*100)


def test_override_position_closes_when_sold_and_a_new_buy_is_tracked() -> None:
    con = db()
    p = managed(con, state="override")
    live.reconcile(con, {}, [sell(100, 99.0, "T1", "2026-11-12")], "2026-11-12")
    assert live.position(con, p["id"])["state"] == "closed"
    buy = live.Fill(trade_id="T2", order_id="O2", symbol="ABC", security_id="1", side="BUY",
                    qty=20, price=120.0, ts="2026-11-20 10:00:00", tag="")  # fmt: skip
    live.reconcile(con, {"ABC": (20, "1")}, [buy], "2026-11-20")
    rows = [(r["state"], r["qty"], r["avg_price"]) for r in live.open_positions(con)]
    assert rows == [("unmanaged", 20, 120.0)]


def test_alerts_do_not_count_against_max_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DHAN_LIVE", raising=False)
    one: live.Action = {"kind": "alert", "position_id": 1, "payload": {"reason": "x"}}
    acts = [one] * (live.MAX_SENDS + 5)
    assert live.send(db(), NoOrders(), acts, live_flag=False) == ["logged"] * len(acts)


def test_a_gtt_we_did_not_set_counts_as_a_pending_sell() -> None:
    con = db()
    managed(con, gtt_id="G1", gtt_last_set='{"trigger": 95.0, "qty": 100}')  # ours
    managed(con, symbol="XYZ", security_id="2", opened="2026-11-03")  # re-adopted, old GTT live
    gtts = {"G1": {"symbol": "ABC", "trigger": 95.0, "qty": 100, "status": "PENDING"},
            "G7": {"symbol": "XYZ", "trigger": 40.0, "qty": 30, "status": "PENDING"},
            "G8": {"symbol": "XYZ", "trigger": 41.0, "qty": 30, "status": "TRIGGERED"}}  # fmt: skip
    assert live.foreign_gtt_qty(con, gtts) == {"XYZ": 30}


# 11. Review fixes 2026-11-29
def _fill(tid: str, side: str, qty: int, px: float, ts: str = "2026-11-10 10:00:00") -> live.Fill:
    return live.Fill(trade_id=tid, order_id="O" + tid, symbol="ABC", security_id="1", side=side,
                     qty=qty, price=px, ts=ts, tag="")  # fmt: skip


def test_holding_bought_earlier_takes_dhan_cost_price() -> None:
    con = db()
    live.reconcile(con, {"ABC": (40, "1")}, [], "2026-11-10", {"ABC": 250.5})
    p = live.open_positions(con)[0]
    assert (p["avg_price"], p["state"]) == (250.5, "unmanaged")


def test_holding_with_no_cost_price_is_never_managed() -> None:
    con = db()
    alerts = live.reconcile(con, {"ABC": (40, "1")}, [], "2026-11-10")
    assert live.open_positions(con)[0]["state"] == "override"
    assert "no cost price" in alerts[0]


def test_buy_filled_at_the_day_low_still_gets_a_stop_below_avg() -> None:
    con = db()
    p = managed(con, state="unmanaged", init_stop=None, stop=None, avg_price=97.0)
    assert live.default_stop(p, bars([97.0, 99.0])) < 97.0


def test_manage_skips_a_zero_risk_position_instead_of_crashing() -> None:
    import duckdb

    eod = duckdb.connect()
    eod.execute("create table eod(date text, symbol text, open double, high double, low double, "
                "close double)")  # fmt: skip
    eod.execute("insert into eod values('2026-11-02', 'ABC', 101, 104, 100, 102)")
    con = db()
    managed(con, init_stop=100.0, stop=100.0, avg_price=100.0)
    out = live.manage(con, eod, live_flag=False, today="2026-11-03", dh=NoOrders())
    assert live.position(con, 1)["state"] == "override"
    assert any("override" in line for line in out)


def test_same_day_re_entry_opens_a_second_position() -> None:
    con = db()
    live.reconcile(con, {"ABC": (10, "1")}, [_fill("T1", "BUY", 10, 100.0)], "2026-11-10")
    live.reconcile(con, {}, [_fill("T2", "SELL", 10, 98.0)], "2026-11-10")
    live.reconcile(con, {"ABC": (5, "1")}, [_fill("T3", "BUY", 5, 99.0)], "2026-11-10")
    states = [r["state"] for r in con.execute("select state from positions order by id")]
    assert states == ["closed", "unmanaged"]


def test_old_schema_is_migrated_and_keeps_rows(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    legacy = "r_realised real, unique(symbol, opened))"
    old.execute(live.SCHEMA[0].replace("r_realised real)", legacy))
    old.execute("insert into positions(symbol, security_id, source, state, opened, qty, avg_price)"
                " values('ABC', '1', 'manual', 'closed', '2026-11-10', 0, 100)")  # fmt: skip
    old.commit()
    old.close()
    con = live.connect(path)
    con.execute("insert into positions(symbol, security_id, source, state, opened, qty, avg_price)"
                " values('ABC', '1', 'manual', 'unmanaged', '2026-11-10', 5, 99)")  # fmt: skip
    assert con.execute("select count(*) from positions").fetchone()[0] == 2


def test_reconcile_failure_leaves_fills_unseen(monkeypatch: pytest.MonkeyPatch) -> None:
    con = db()
    managed(con, qty=100)
    con.commit()

    def boom(*_a: object) -> tuple[float, int]:
        raise RuntimeError("mid-reconcile")

    monkeypatch.setattr(live, "_sold", boom)
    with pytest.raises(RuntimeError):
        live.reconcile(con, {"ABC": (50, "1")}, [_fill("T9", "SELL", 50, 110.0)], "2026-11-10")
    con.rollback()  # what closing the crashed process's connection does
    assert con.execute("select count(*) from fills").fetchone()[0] == 0
    assert live.position(con, 1)["qty"] == 100
