"""Payloads copy the response examples in dhanhq.co/docs/v2 (read 2026-11-20); no live calls."""

import json
import os
import threading
import time
import urllib.error
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from axiom_data.vendors.dhan import (
    DhanClient,
    DhanError,
    TokenProvider,
    parse_chain,
    parse_positions,
    urllib_transport,
)

DOC_POSITION_EQ = {
    "dhanClientId": "1000000009",
    "tradingSymbol": "TCS",
    "securityId": "11536",
    "positionType": "LONG",
    "exchangeSegment": "NSE_EQ",
    "productType": "CNC",
    "buyAvg": 3345.8,
    "buyQty": 40,
    "costPrice": 3215.0,
    "sellAvg": 0.0,
    "sellQty": 0,
    "netQty": 40,
    "realizedProfit": 0.0,
    "unrealizedProfit": 6122.0,
    "drvExpiryDate": "0001-01-01",
    "drvOptionType": None,
    "drvStrikePrice": 0.0,
}
FNO_PUT = {
    **DOC_POSITION_EQ,
    "tradingSymbol": "NIFTY-Nov2026-24000-PE",
    "securityId": "42529",
    "positionType": "SHORT",
    "exchangeSegment": "NSE_FNO",
    "productType": "MARGIN",
    "netQty": -75,
    "realizedProfit": 120.5,
    "unrealizedProfit": -900.0,
    "drvExpiryDate": "2026-11-24",
    "drvOptionType": "PUT",
    "drvStrikePrice": 24000.0,
}
FNO_CLOSED = {**FNO_PUT, "securityId": "42530", "netQty": 0}
FNO_FUT = {
    **FNO_PUT,
    "tradingSymbol": "NIFTY-Nov2026-FUT",
    "securityId": "35001",
    "netQty": 75,
    "drvOptionType": None,
    "drvStrikePrice": 0.0,
}

DOC_CHAIN = {
    "data": {
        "last_price": 25642.8,
        "oc": {
            "25650.000000": {
                "ce": {
                    "average_price": 146.99,
                    "greeks": {
                        "delta": 0.53871,
                        "theta": -15.1539,
                        "gamma": 0.00132,
                        "vega": 12.18593,
                    },
                    "implied_volatility": 9.789193798280868,
                    "last_price": 134,
                    "oi": 3786445,
                    "previous_close_price": 244.85,
                    "previous_oi": 402220,
                    "previous_volume": 31931705,
                    "security_id": 42528,
                    "top_ask_price": 134,
                    "top_ask_quantity": 1365,
                    "top_bid_price": 133.55,
                    "top_bid_quantity": 1625,
                    "volume": 117567970,
                },
                "pe": {
                    "average_price": 134.62,
                    "greeks": {
                        "delta": -0.46732,
                        "theta": -10.61131,
                        "gamma": 0.00109,
                        "vega": 12.2025,
                    },
                    "implied_volatility": 11.939337251984934,
                    "last_price": 132.8,
                    "oi": 3096145,
                    "previous_close_price": 101.45,
                    "previous_oi": 2327260,
                    "previous_volume": 81224780,
                    "security_id": 42529,
                    "top_ask_price": 132.75,
                    "top_ask_quantity": 390,
                    "top_bid_price": 132.45,
                    "top_bid_quantity": 65,
                    "volume": 157009970,
                },
            }
        },
    },
    "status": "success",
}


def test_positions_keep_open_fno_legs_only() -> None:
    legs = parse_positions([DOC_POSITION_EQ, FNO_PUT, FNO_CLOSED, FNO_FUT])
    assert [leg.security_id for leg in legs] == [42529, 35001]
    put, fut = legs
    assert (put.net_qty, put.option, put.strike, put.expiry) == (
        -75,
        "PE",
        24000.0,
        date(2026, 11, 24),
    )
    assert (put.realized, put.unrealized) == (120.5, -900.0)
    assert (fut.option, fut.strike) == (None, None)


def test_chain_parses_doc_example() -> None:
    c = parse_chain(DOC_CHAIN)
    assert c.spot == 25642.8
    ce, pe = c.strikes[25650.0]["CE"], c.strikes[25650.0]["PE"]
    assert (ce.security_id, ce.bid, ce.ask, ce.prev_close, ce.oi, ce.prev_oi) == (
        42528,
        133.55,
        134.0,
        244.85,
        3786445.0,
        402220.0,
    )
    assert (pe.broker_iv, pe.broker_delta) == (11.939337251984934, -0.46732)


class Recorder:
    def __init__(self, replies: list[Any]) -> None:
        self.calls: list[tuple[str, str, dict[str, str], Any]] = []
        self.replies = replies

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> Any:
        self.calls.append((method, url, headers, None if body is None else json.loads(body)))
        return self.replies.pop(0)


def no_sleep(seconds: float) -> None:
    return None


def test_client_sends_documented_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder(
        [
            [FNO_PUT],
            {"data": ["2026-11-24", "2026-12-29"], "status": "success"},
            DOC_CHAIN,
            {"close": [1.0, 2.0]},
        ]
    )
    c = DhanClient("1000000001", "secret-token", rec)
    monkeypatch.setattr(time, "sleep", no_sleep)
    assert c.positions()[0].security_id == 42529
    assert c.expiries(13, "IDX_I") == [date(2026, 11, 24), date(2026, 12, 29)]
    assert c.option_chain(13, "IDX_I", date(2026, 11, 24)).spot == 25642.8
    assert c.daily_closes(13, "IDX_I", "INDEX", date(2026, 9, 1), date(2026, 11, 20)) == [1.0, 2.0]
    methods_urls = [(m, u) for m, u, _, _ in rec.calls]
    assert methods_urls == [
        ("GET", "https://api.dhan.co/v2/positions"),
        ("POST", "https://api.dhan.co/v2/optionchain/expirylist"),
        ("POST", "https://api.dhan.co/v2/optionchain"),
        ("POST", "https://api.dhan.co/v2/charts/historical"),
    ]
    assert all(
        h["access-token"] == "secret-token" and h["client-id"] == "1000000001"
        for _, _, h, _ in rec.calls
    )
    assert rec.calls[2][3] == {
        "UnderlyingScrip": 13,
        "UnderlyingSeg": "IDX_I",
        "Expiry": "2026-11-24",
    }
    assert rec.calls[3][3]["instrument"] == "INDEX" and rec.calls[3][3]["securityId"] == "13"


def test_same_chain_request_waits_three_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    slept: list[float] = []
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", slept.append)
    c = DhanClient("1", "t", Recorder([DOC_CHAIN, DOC_CHAIN, DOC_CHAIN]))
    c.option_chain(13, "IDX_I", date(2026, 11, 24))
    clock[0] += 1.0
    c.option_chain(13, "IDX_I", date(2026, 11, 24))
    c.option_chain(13, "IDX_I", date(2026, 12, 29))  # a different request is not throttled
    assert slept == [pytest.approx(2.0)]


def test_missing_credentials_refused() -> None:
    with pytest.raises(ValueError):
        DhanClient("", "t")


def test_error_never_carries_the_token() -> None:
    e = DhanError(401, "/positions", "Invalid token")
    assert "secret" not in str(e) and e.status == 401


IST = timezone(timedelta(hours=5, minutes=30))


def epoch(y: int, m: int, d: int, hh: int, mm: int) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=IST).timestamp())


def test_intraday_bars_carry_ist_timestamps() -> None:
    rec = Recorder(
        [
            {
                "open": [100.0, 101.0],
                "high": [102.0, 103.0],
                "low": [99.0, 100.5],
                "close": [101.0, 102.5],
                "volume": [10, 20],
                "timestamp": [epoch(2026, 11, 20, 9, 15), epoch(2026, 11, 20, 9, 20)],
            }
        ]
    )
    bars = DhanClient("1", "secret-token", rec).intraday_5m(
        13, "IDX_I", "INDEX", date(2026, 11, 20), date(2026, 11, 20)
    )
    assert [b.ts for b in bars] == [
        datetime(2026, 11, 20, 9, 15, tzinfo=IST),
        datetime(2026, 11, 20, 9, 20, tzinfo=IST),
    ]
    assert all(b.ts.utcoffset() == timedelta(hours=5, minutes=30) for b in bars)
    assert (bars[1].open, bars[1].high, bars[1].low, bars[1].close, bars[1].volume) == (
        101.0,
        103.0,
        100.5,
        102.5,
        20.0,
    )
    method, url, _, body = rec.calls[0]
    assert (method, url) == ("POST", "https://api.dhan.co/v2/charts/intraday")
    assert body["interval"] == "5" and body["securityId"] == "13"


def test_200_day_intraday_request_is_three_calls_of_at_most_90_days() -> None:
    rec = Recorder([{}, {}, {}])
    start, end = date(2026, 1, 1), date(2026, 7, 19)  # 200 days inclusive
    assert DhanClient("1", "t", rec).intraday_5m(13, "IDX_I", "INDEX", start, end) == []
    assert len(rec.calls) == 3
    spans = [
        (date.fromisoformat(c[3]["fromDate"][:10]), date.fromisoformat(c[3]["toDate"][:10]))
        for c in rec.calls
    ]
    assert all((b - a).days + 1 <= 90 for a, b in spans)
    assert spans[0][0] == start and spans[-1][1] == end
    assert all(spans[i + 1][0] == spans[i][1] + timedelta(days=1) for i in range(2))


def test_daily_bars_are_dated_ohlc() -> None:
    rec = Recorder(
        [
            {
                "open": [1.0],
                "high": [3.0],
                "low": [0.5],
                "close": [2.0],
                "volume": [5],
                "timestamp": [epoch(2026, 11, 20, 0, 0)],
            }
        ]
    )
    (bar,) = DhanClient("1", "t", rec).daily_bars(
        13, "IDX_I", "INDEX", date(2026, 11, 1), date(2026, 11, 21)
    )
    assert (bar.ts.date(), bar.open, bar.high, bar.low, bar.close) == (
        date(2026, 11, 20),
        1.0,
        3.0,
        0.5,
        2.0,
    )


class Scripted:
    """Transport that replays replies; an Exception reply is raised."""

    def __init__(self, replies: list[Any], on_first_call: Callable[[], None] | None = None) -> None:
        self.calls: list[str] = []
        self.replies = replies
        self.on_first_call = on_first_call

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> Any:
        if self.on_first_call and not self.calls:
            self.on_first_call()
        self.calls.append(headers["access-token"])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def token_file(tmp_path: Path, text: str, mtime_ns: int) -> Path:
    p = tmp_path / "dhan.token"
    p.write_text(text)
    os.utime(p, ns=(mtime_ns, mtime_ns))
    return p


def rotate(tmp_path: Path) -> None:
    token_file(tmp_path, "tok-new-BBB", 2_000_000_000)


def test_401_with_unchanged_token_file_raises_after_one_call(tmp_path: Path) -> None:
    p = token_file(tmp_path, "tok-old-AAA\n", 1_000_000_000)
    tr = Scripted([DhanError(401, "/positions", "expired")])
    c = DhanClient("1", TokenProvider.from_env({"DHAN_TOKEN_FILE": str(p)}), tr)
    with pytest.raises(DhanError) as ei:
        c.positions()
    assert tr.calls == ["tok-old-AAA"]
    assert ei.value.status == 401


def test_401_after_token_file_changed_retries_once_with_new_token(tmp_path: Path) -> None:
    p = token_file(tmp_path, "tok-old-AAA", 1_000_000_000)
    # the operator rotates the token while the request is in flight
    tr = Scripted(
        [DhanError(401, "/positions", "expired"), [FNO_PUT]],
        lambda: rotate(tmp_path),
    )
    c = DhanClient("1", TokenProvider.from_env({"DHAN_TOKEN_FILE": str(p)}), tr)
    assert c.positions()[0].security_id == 42529
    assert tr.calls == ["tok-old-AAA", "tok-new-BBB"]


def test_second_401_after_refresh_is_not_retried_again(tmp_path: Path) -> None:
    p = token_file(tmp_path, "tok-old-AAA", 1_000_000_000)
    tr = Scripted(
        [DhanError(401, "/positions", "x"), DhanError(401, "/positions", "x")],
        lambda: rotate(tmp_path),
    )
    c = DhanClient("1", TokenProvider.from_env({"DHAN_TOKEN_FILE": str(p)}), tr)
    with pytest.raises(DhanError):
        c.positions()
    assert len(tr.calls) == 2


def test_file_change_is_picked_up_without_a_401(tmp_path: Path) -> None:
    p = token_file(tmp_path, "tok-old-AAA", 1_000_000_000)
    prov = TokenProvider.from_env({"DHAN_TOKEN_FILE": str(p)})
    assert prov.token() == "tok-old-AAA"
    token_file(tmp_path, "tok-new-BBB", 2_000_000_000)
    assert prov.token() == "tok-new-BBB"


def test_env_token_is_the_fallback_and_cannot_refresh() -> None:
    prov = TokenProvider.from_env({"DHAN_ACCESS_TOKEN": "tok-env-CCC"})
    assert prov.token() == "tok-env-CCC"
    tr = Scripted([DhanError(401, "/positions", "expired")])
    with pytest.raises(DhanError):
        DhanClient("1", prov, tr).positions()
    assert tr.calls == ["tok-env-CCC"]


def test_no_token_source_is_refused() -> None:
    with pytest.raises(ValueError):
        TokenProvider.from_env({})


def test_no_message_or_repr_contains_the_token(tmp_path: Path) -> None:
    p = token_file(tmp_path, "tok-old-AAA", 1_000_000_000)
    prov = TokenProvider.from_env({"DHAN_TOKEN_FILE": str(p)})
    echo = DhanError(401, "/positions", "bad token tok-old-AAA")
    tr = Scripted([echo])
    c = DhanClient("1", prov, tr)
    with pytest.raises(DhanError) as ei:
        c.positions()
    shown = [str(ei.value), repr(ei.value), repr(prov), repr(c), str(prov)]
    assert not any("tok-old-AAA" in s for s in shown)


def test_client_repr_hides_the_client_id() -> None:
    assert "cid-9Z9Z" not in repr(DhanClient("cid-9Z9Z", "tok-x", Scripted([])))


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/ok":
            body = b'{"data": [1, 2]}'
            self.send_response(200)
        elif self.path == "/echo":  # the credential straddles DhanError's 200-character cut
            body = b"x" * 195 + str(self.headers["access-token"]).encode()
            self.send_response(401)
        else:
            body = b"unauthorised"
            self.send_response(401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def local_server() -> Any:
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
    t.join()


HDRS = {"access-token": "tok-sock-1", "client-id": "cid-1"}


def test_real_transport_returns_parsed_json_over_a_socket(local_server: str) -> None:
    assert urllib_transport("GET", local_server + "/ok", HDRS, None) == {"data": [1, 2]}


def test_real_transport_401_raises_dhan_error_without_the_token(local_server: str) -> None:
    with pytest.raises(DhanError) as ei:
        urllib_transport("GET", local_server + "/nope", HDRS, None)
    assert ei.value.status == 401
    assert "tok-sock-1" not in str(ei.value)


def test_real_transport_redacts_an_echoed_token_before_the_cut(local_server: str) -> None:
    with pytest.raises(DhanError) as ei:
        urllib_transport("GET", local_server + "/echo", HDRS, None)
    assert "tok-s" not in str(ei.value)


def test_real_transport_refused_connection_raises_url_error_without_the_token() -> None:
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    srv.server_close()  # port is now closed
    with pytest.raises(urllib.error.URLError) as ei:
        urllib_transport("GET", f"http://127.0.0.1:{port}/ok", HDRS, None)
    assert "tok-sock-1" not in str(ei.value)
