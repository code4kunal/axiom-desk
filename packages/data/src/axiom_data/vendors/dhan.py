"""Read-only DhanHQ v2 client: positions, option chain, expiry list, daily candles (U4, read half).

Shapes follow dhanhq.co/docs/v2 (portfolio, option-chain, historical-data, annexure),
read 2026-11-20.
No order endpoint exists here: data calls need no static IP, order placement does.
The access token is passed in, never logged, and never part of an error message.
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

BASE = "https://api.dhan.co/v2"
NIFTY = (13, "IDX_I")  # UnderlyingScrip / UnderlyingSeg from the option-chain doc example
CHAIN_MIN_INTERVAL_S = 3.0  # "one unique request every 3 seconds"

Transport = Callable[[str, str, dict[str, str], bytes | None], Any]


class DhanError(RuntimeError):
    def __init__(self, status: int, path: str, detail: str) -> None:
        super().__init__(f"Dhan {path} failed with HTTP {status}: {detail[:200]}")
        self.status = status


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Any:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise DhanError(e.code, url.removeprefix(BASE), e.read().decode(errors="replace")) from None


@dataclass(frozen=True, slots=True)
class Leg:
    security_id: int
    symbol: str
    segment: str
    net_qty: int  # units, signed; lots x lot size
    option: str | None  # "CE", "PE", or None for a future
    strike: float | None
    expiry: date | None
    realized: float
    unrealized: float


@dataclass(frozen=True, slots=True)
class Side:
    security_id: int
    bid: float
    ask: float
    ltp: float
    prev_close: float
    oi: float
    prev_oi: float
    volume: float
    broker_iv: float  # percent, as Dhan sends it
    broker_delta: float


@dataclass(frozen=True, slots=True)
class Chain:
    spot: float
    strikes: dict[float, dict[str, Side]]  # strike -> {"CE": Side, "PE": Side}


def parse_positions(rows: list[dict[str, Any]]) -> list[Leg]:
    """Open F&O legs only (netQty != 0)."""
    legs: list[Leg] = []
    for r in rows:
        if r.get("exchangeSegment") != "NSE_FNO" or int(r.get("netQty") or 0) == 0:
            continue
        opt = {"CALL": "CE", "PUT": "PE"}.get(str(r.get("drvOptionType") or "").upper())
        exp = str(r.get("drvExpiryDate") or "")[:10]
        legs.append(
            Leg(
                security_id=int(r["securityId"]),
                symbol=str(r.get("tradingSymbol") or ""),
                segment="NSE_FNO",
                net_qty=int(r["netQty"]),
                option=opt,
                strike=float(r["drvStrikePrice"]) if opt else None,
                expiry=date.fromisoformat(exp) if exp and not exp.startswith("0001") else None,
                realized=float(r.get("realizedProfit") or 0.0),
                unrealized=float(r.get("unrealizedProfit") or 0.0),
            )
        )
    return legs


def _greeks(side: dict[str, Any]) -> dict[str, Any]:
    g: dict[str, Any] = side.get("greeks") or {}
    return g


def parse_chain(payload: dict[str, Any]) -> Chain:
    data = payload["data"]
    strikes: dict[float, dict[str, Side]] = {}
    for k, row in data["oc"].items():
        sides: dict[str, Side] = {}
        for key, name in (("ce", "CE"), ("pe", "PE")):
            s = row.get(key)
            if not s:
                continue
            sides[name] = Side(
                security_id=int(s.get("security_id") or 0),
                bid=float(s.get("top_bid_price") or 0.0),
                ask=float(s.get("top_ask_price") or 0.0),
                ltp=float(s.get("last_price") or 0.0),
                prev_close=float(s.get("previous_close_price") or 0.0),
                oi=float(s.get("oi") or 0.0),
                prev_oi=float(s.get("previous_oi") or 0.0),
                volume=float(s.get("volume") or 0.0),
                broker_iv=float(s.get("implied_volatility") or 0.0),
                broker_delta=float(_greeks(s).get("delta") or 0.0),
            )
        strikes[float(k)] = sides
    return Chain(spot=float(data["last_price"]), strikes=strikes)


class DhanClient:
    def __init__(
        self, client_id: str, access_token: str, transport: Transport = urllib_transport
    ) -> None:
        if not client_id or not access_token:
            raise ValueError("Dhan client id and access token are required")
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "access-token": access_token,
            "client-id": client_id,
        }
        self._transport = transport
        self._last_chain_call: dict[str, float] = {}

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        raw = None if body is None else json.dumps(body).encode()
        return self._transport(method, BASE + path, self._headers, raw)

    def positions(self) -> list[Leg]:
        return parse_positions(self._call("GET", "/positions") or [])

    def expiries(self, scrip: int, seg: str) -> list[date]:
        out = self._call(
            "POST", "/optionchain/expirylist", {"UnderlyingScrip": scrip, "UnderlyingSeg": seg}
        )
        return [date.fromisoformat(d) for d in out["data"]]

    def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain:
        key = f"{scrip}:{seg}:{expiry}"
        wait = CHAIN_MIN_INTERVAL_S - (time.monotonic() - self._last_chain_call.get(key, -1e9))
        if wait > 0:
            time.sleep(wait)
        self._last_chain_call[key] = time.monotonic()
        return parse_chain(
            self._call(
                "POST",
                "/optionchain",
                {"UnderlyingScrip": scrip, "UnderlyingSeg": seg, "Expiry": expiry.isoformat()},
            )
        )

    def daily_closes(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[float]:
        """Daily closes in [start, end) (the doc says toDate is non-inclusive)."""
        out = self._call(
            "POST",
            "/charts/historical",
            {
                "securityId": str(security_id),
                "exchangeSegment": seg,
                "instrument": instrument,
                "expiryCode": 0,
                "oi": False,
                "fromDate": start.isoformat(),
                "toDate": end.isoformat(),
            },
        )
        return [float(c) for c in out.get("close", [])]
