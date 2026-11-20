"""Payloads copy the response examples in dhanhq.co/docs/v2 (read 2026-11-20); no live calls."""

import json
import time
from datetime import date
from typing import Any

import pytest
from axiom_data.vendors.dhan import DhanClient, DhanError, parse_chain, parse_positions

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
