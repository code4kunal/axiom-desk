"""dhan_io pure logic + paper-mode guard. No network: instruments are passed in, dh is a fake."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import dhan_io
import pandas as pd
import pytest
import store

SETUP = {
    "id": 7,
    "symbol": "RELIANCE",
    "side": "long",
    "entry": 1400.0,
    "stop": 1380.0,
    "target": 1460.0,
}
INSTS: dict[str, dhan_io.Instrument] = {
    "RELIANCE": {"security_id": "2885", "tick": 0.1},
    "TCS": {"security_id": "11536", "tick": 0.1},
}


class FakeDhan:
    def __init__(self, ltp: float = 1401.0) -> None:
        self.placed: list[dict[str, Any]] = []
        self.ltp = ltp

    def place_super_order(self, **kw: Any) -> dict[str, Any]:
        self.placed.append(kw)
        return {"status": "success", "data": {"orderId": "1"}}

    def ticker_data(self, securities: object) -> dict[str, Any]:
        return {
            "status": "success",
            "data": {"NSE_EQ": {"2885": {"last_price": self.ltp}}},
        }


@pytest.fixture
def log(tmp_path: Path) -> sqlite3.Connection:
    return dhan_io.orders_db(tmp_path / "o.db")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def noop(_x: object) -> None:
        return None

    monkeypatch.setattr(dhan_io.notify, "send", noop)
    monkeypatch.setattr(dhan_io.time, "sleep", noop)
    monkeypatch.setattr(dhan_io.requests, "get", None)  # any HTTP attempt fails loudly
    for k in ("DHAN_LIVE", "DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def no_kill_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(dhan_io, "KILL", tmp_path / "KILL")  # absent unless a test touches it


def test_parse_scrip_master_nse_equity_only_tick_in_rupees() -> None:
    df = pd.DataFrame(
        {
            "SEM_EXM_EXCH_ID": ["NSE", "NSE", "BSE", "NSE", "NSE", "NSE"],
            "SEM_INSTRUMENT_NAME": [
                "EQUITY",
                "EQUITY",
                "EQUITY",
                "OPTSTK",
                "EQUITY",
                "EQUITY",
            ],
            "SEM_SERIES": ["EQ", "SG", "A", "EQ", "BE", "EQ"],
            "SEM_TRADING_SYMBOL": [
                "RELIANCE",
                "GSEC",
                "RELIANCE",
                "RELIANCE",
                "XYZ",
                "XYZ",
            ],
            "SEM_SMST_SECURITY_ID": [2885, 1, 500325, 99, 111, 222],
            "SEM_TICK_SIZE": [10.0, 1.0, 5.0, 5.0, 1.0, 5.0],
        }
    )
    m = dhan_io.parse_scrip_master(df)
    assert m == {
        "RELIANCE": {"security_id": "2885", "tick": 0.1},
        "XYZ": {"security_id": "222", "tick": 0.05},
    }


def test_bars_from_response_ist_dates() -> None:
    resp = {
        "status": "success",
        "data": {
            "open": [1],
            "high": [2],
            "low": [0.5],
            "close": [1.5],
            "volume": [10],
            "timestamp": [1764302100],
        },
    }  # 2025-11-28 03:55 UTC = 09:25 IST
    df = dhan_io.bars_from_response(resp)
    assert list(df.columns) == ["date", "open", "high", "low", "close", "volume"]
    assert (df["date"].iloc[0].hour, df["date"].iloc[0].minute) == (9, 25)


def test_bars_from_response_failure_raises() -> None:
    with pytest.raises(dhan_io.DhanError):
        dhan_io.bars_from_response({"status": "failure", "remarks": "x", "data": ""})


def test_super_order_kwargs() -> None:
    kw = dhan_io.super_order_kwargs(SETUP, "2885", 0.1, risk=1000, trail_r=0.5)
    assert kw == {
        "security_id": "2885",
        "exchange_segment": "NSE_EQ",
        "transaction_type": "BUY",
        "quantity": 50,
        "order_type": "LIMIT",
        "product_type": "CNC",
        "price": 1400.0,
        "targetPrice": 1460.0,
        "stopLossPrice": 1380.0,
        "trailingJump": 10.0,
        "tag": "swing7",
    }
    assert (
        dhan_io.super_order_kwargs(SETUP, "2885", 0.1, risk=1000, trail_r=0)["trailingJump"] == 0.0
    )


@pytest.mark.parametrize(
    "change, risk",
    [
        ({"side": "short"}, 1000),
        ({"stop": 1400.0}, 1000),
        ({"target": 1390.0}, 1000),
        ({}, 10),
    ],
)
def test_super_order_kwargs_rejects(change: dict[str, Any], risk: float) -> None:
    with pytest.raises(ValueError):
        dhan_io.super_order_kwargs({**SETUP, **change}, "2885", 0.1, risk=risk)


def test_entry_gate() -> None:
    assert dhan_io.entry_gate(1399.9, 1400.0)
    assert dhan_io.entry_gate(None, 1400.0) == "ltp unknown"
    assert dhan_io.entry_gate(1400.0, 1400.0) is None


@pytest.mark.parametrize(
    "flag, env, live",
    [
        (False, None, False),
        (True, None, False),
        (False, "1", False),
        (True, "0", False),
        (True, "1", True),
    ],
)
def test_place_live_guard(
    log: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    flag: bool,
    env: str | None,
    live: bool,
) -> None:
    if env is not None:
        monkeypatch.setenv("DHAN_LIVE", env)
    dh = FakeDhan()
    res = dhan_io.place(log, 7, "RELIANCE", {"price": 1.0}, live_flag=flag, dh=dh)
    assert bool(dh.placed) is live
    assert res["mode"] == ("live" if live else "paper")
    row = log.execute("select mode, status, payload from orders").fetchone()
    assert (row["mode"], row["status"], json.loads(row["payload"])) == (
        res["mode"],
        res["status"],
        {"price": 1.0},
    )


def _watchlist(tmp_path: Path) -> sqlite3.Connection:
    con = store.connect(tmp_path / "w.db")
    ss = "strong start gap 1.0% rvol 2.0"
    store.add(
        con,
        "2026-11-30",
        "RELIANCE",
        0,
        "tight_flag",
        "long",
        1400.0,
        1380.0,
        1460.0,
        ss,
    )
    store.add(con, "2026-11-30", "NOMATCH", 0, "tight_flag", "long", 100.0, 95.0, 110.0, ss)
    store.add(con, "2026-11-30", "TCS", 0, "tight_flag", "long", 3000.0, 2950.0, 3100.0, None)
    return con


def test_run_order_paper_end_to_end_and_idempotent(tmp_path: Path, log: sqlite3.Connection) -> None:
    con = _watchlist(tmp_path)
    lines = dhan_io.run_order(1000, live=True, con=con, log=log, today="2026-11-30", insts=INSTS)
    assert len(lines) == 1 and lines[0].startswith(
        "PAPER logged RELIANCE x50"
    )  # TCS: no strong start
    dhan_io.run_order(1000, con=con, log=log, today="2026-11-30", insts=INSTS)
    assert (
        log.execute("select count(*) from orders").fetchone()[0] == 1
    )  # re-run does not duplicate


def test_run_order_live_needs_breakout(
    tmp_path: Path, log: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DHAN_LIVE", "1")
    con = _watchlist(tmp_path)
    for ltp, n in ((1399.0, 0), (1401.0, 1)):
        dh = FakeDhan(ltp)
        monkeypatch.setattr(dhan_io, "client", lambda dh=dh: (dh, None))
        dhan_io.run_order(1000, live=True, con=con, log=log, today="2026-11-30", insts=INSTS)
        assert len(dh.placed) == n


def _leg(name: str, status: str) -> dict[str, str]:
    return {"legName": name, "orderStatus": status}


def test_status_from_super() -> None:
    assert dhan_io.status_from_super({"orderStatus": "PENDING"}) is None
    assert dhan_io.status_from_super({"orderStatus": "TRADED"}) == "triggered"
    assert dhan_io.status_from_super({"orderStatus": "REJECTED"}) == "cancelled"
    assert (
        dhan_io.status_from_super(
            {"orderStatus": "TRADED", "legDetails": [_leg("TARGET_LEG", "TRADED")]}
        )
        == "target"
    )
    assert (
        dhan_io.status_from_super(
            {
                "orderStatus": "TRADED",
                "legDetails": [
                    _leg("STOP_LOSS_LEG", "TRADED"),
                    _leg("TARGET_LEG", "CANCELLED"),
                ],
            }
        )
        == "stopped"
    )


def test_setup_id_from_tag() -> None:
    assert dhan_io.setup_id_from_tag("swing147") == 147
    assert dhan_io.setup_id_from_tag("other1") is None
    assert dhan_io.setup_id_from_tag(None) is None


def test_super_order_kwargs_rounds_to_dhan_tick() -> None:
    kw = dhan_io.super_order_kwargs(
        {**SETUP, "entry": 245.24, "stop": 233.81, "target": 279.53}, "1", 0.05, risk=1000
    )
    assert (kw["price"], kw["stopLossPrice"], kw["targetPrice"]) == (245.25, 233.8, 279.55)


def test_super_order_qty_capped_by_notional() -> None:
    # risk 5000 on a 20-rupee stop would buy 250 x 1400 = 3.5L; the cap holds it to 1L
    kw = dhan_io.super_order_kwargs(SETUP, "2885", 0.1, risk=5000, max_notional=100_000)
    assert kw["quantity"] == 71


def test_super_order_rejects_flat_opening_bar() -> None:
    with pytest.raises(ValueError, match="under"):
        dhan_io.super_order_kwargs({**SETUP, "stop": 1399.9}, "2885", 0.1, risk=1000)


def test_kill_file_blocks_live_entry_then_allows_retry(
    log: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DHAN_LIVE", "1")
    dhan_io.KILL.touch()
    dh = FakeDhan()
    assert dhan_io.place(log, 7, "RELIANCE", {"price": 1.0}, True, dh)["status"] == "killed"
    assert dh.placed == [] and not dhan_io.already_sent(log, 7, "live")
    dhan_io.KILL.unlink()
    assert dhan_io.place(log, 7, "RELIANCE", {"price": 1.0}, True, dh)["status"] == "placed"
    assert dhan_io.already_sent(log, 7, "live")


class RejectingDhan(FakeDhan):
    def place_super_order(self, **kw: Any) -> dict[str, Any]:
        self.placed.append(kw)
        return {"status": "failure", "remarks": "timeout"}


class CrashingDhan(FakeDhan):
    def place_super_order(self, **kw: Any) -> dict[str, Any]:
        raise ConnectionError("dropped mid-call")


def test_failed_or_crashed_live_send_is_never_resent(
    log: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DHAN_LIVE", "1")
    assert dhan_io.place(log, 7, "X", {}, True, RejectingDhan())["status"] == "failed"
    assert dhan_io.already_sent(log, 7, "live")  # Dhan may have accepted it anyway
    with pytest.raises(ConnectionError):
        dhan_io.place(log, 8, "Y", {}, True, CrashingDhan())
    assert dhan_io.already_sent(log, 8, "live")  # 'sending' row survives the crash
