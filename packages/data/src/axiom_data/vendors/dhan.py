"""Read-only DhanHQ v2 client: positions, option chain, expiry list, daily candles (U4, read half).

Shapes follow dhanhq.co/docs/v2 (portfolio, option-chain, historical-data, annexure),
read 2026-11-20.
No order endpoint exists here: data calls need no static IP, order placement does.
The access token is passed in, never logged, and never part of an error message.
"""

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE = "https://api.dhan.co/v2"
NIFTY = (13, "IDX_I")  # UnderlyingScrip / UnderlyingSeg from the option-chain doc example
CHAIN_MIN_INTERVAL_S = 3.0  # "one unique request every 3 seconds"
IST = timezone(timedelta(hours=5, minutes=30))  # India has no DST, so a fixed offset is exact
INTRADAY_MAX_DAYS = 90  # per the task brief; not re-checked against the live docs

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
        detail = e.read().decode(errors="replace")
        if token := headers.get("access-token"):  # before DhanError cuts it, or a part survives
            detail = detail.replace(token, "<redacted>")
        raise DhanError(e.code, url.removeprefix(BASE), detail) from None


class TokenProvider:
    """Access token from DHAN_TOKEN_FILE (re-read when the file changes) or DHAN_ACCESS_TOKEN.

    The token never appears in repr or str.
    """

    def __init__(self, path: Path | None, fixed: str | None) -> None:
        if path is None and not fixed:
            raise ValueError("set DHAN_TOKEN_FILE or DHAN_ACCESS_TOKEN")
        self._path = path
        self._token = (fixed or "").strip()
        self._sig: tuple[int, int] | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "TokenProvider":
        f = environ.get("DHAN_TOKEN_FILE")
        return cls(Path(f) if f else None, environ.get("DHAN_ACCESS_TOKEN"))

    def __repr__(self) -> str:
        return f"TokenProvider(file={self._path is not None})"

    def _read(self) -> str:
        assert self._path is not None
        st = self._path.stat()
        token = self._path.read_text().strip()
        self._token, self._sig = token, (st.st_mtime_ns, st.st_size)  # token first: no stale match
        return token

    def token(self) -> str:
        if self._path is None:
            return self._token
        st = self._path.stat()
        # shortcut: a rewrite with identical mtime and size goes unseen until a 401, then reload()
        return self._token if self._sig == (st.st_mtime_ns, st.st_size) else self._read()

    def reload(self) -> str:
        """Force a re-read; an env token cannot refresh, so it comes back unchanged."""
        return self.token() if self._path is None else self._read()


@dataclass(frozen=True, slots=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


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


def _daily_body(
    security_id: int, seg: str, instrument: str, start: date, end: date
) -> dict[str, Any]:
    return {
        "securityId": str(security_id),
        "exchangeSegment": seg,
        "instrument": instrument,
        "expiryCode": 0,
        "oi": False,
        "fromDate": start.isoformat(),
        "toDate": end.isoformat(),
    }


class DhanClient:
    def __init__(
        self,
        client_id: str,
        access_token: str | TokenProvider,
        transport: Transport = urllib_transport,
    ) -> None:
        if not client_id or not access_token:
            raise ValueError("Dhan client id and access token are required")
        self._client_id = client_id
        self._tokens = (
            access_token
            if isinstance(access_token, TokenProvider)
            else TokenProvider(None, access_token)
        )
        self._transport = transport
        self._last_chain_call: dict[str, float] = {}

    def __repr__(self) -> str:
        return "DhanClient()"  # the client id is a credential too

    def _send(self, method: str, path: str, raw: bytes | None, token: str) -> Any:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "access-token": token,
            "client-id": self._client_id,
        }
        try:
            return self._transport(method, BASE + path, headers, raw)
        except DhanError as e:
            if token in str(e):  # a server may echo the credential back
                raise DhanError(e.status, path, "<redacted>") from None
            raise

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        raw = None if body is None else json.dumps(body).encode()
        token = self._tokens.token()
        try:
            return self._send(method, path, raw, token)
        except DhanError as e:
            if e.status != 401:
                raise
            fresh = self._tokens.reload()
            if fresh == token:  # same credential would fail the same way: no retry storm
                raise
            return self._send(method, path, raw, fresh)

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
            "POST", "/charts/historical", _daily_body(security_id, seg, instrument, start, end)
        )
        return [float(c) for c in out.get("close", [])]

    def _bars(self, path: str, body: dict[str, Any]) -> list[Bar]:
        out: dict[str, Any] = self._call("POST", path, body) or {}
        cols: list[list[Any]] = [
            out.get(k, []) for k in ("open", "high", "low", "close", "volume", "timestamp")
        ]
        return [
            Bar(
                datetime.fromtimestamp(float(t), IST),
                float(o),
                float(h),
                float(lo),
                float(c),
                float(v),
            )
            for o, h, lo, c, v, t in zip(*cols, strict=True)
        ]

    def daily_bars(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        """Dated daily OHLC in [start, end); toDate is non-inclusive."""
        # UNVERIFIED: response "timestamp" is epoch seconds, also for daily candles
        return self._bars(
            "/charts/historical", _daily_body(security_id, seg, instrument, start, end)
        )

    def intraday_5m(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        """5-minute bars for the inclusive dates [start, end], one call per 90-day window."""
        # UNVERIFIED: whether /charts/intraday serves NIFTY spot (IDX_I)
        # UNVERIFIED: body keys interval ("5") and fromDate/toDate as "YYYY-MM-DD HH:MM:SS"
        bars: list[Bar] = []
        lo = start
        while lo <= end:
            hi = min(lo + timedelta(days=INTRADAY_MAX_DAYS - 1), end)
            bars += self._bars(
                "/charts/intraday",
                {
                    "securityId": str(security_id),
                    "exchangeSegment": seg,
                    "instrument": instrument,
                    "interval": "5",
                    "oi": False,
                    "fromDate": f"{lo.isoformat()} 09:15:00",
                    "toDate": f"{hi.isoformat()} 15:30:00",
                },
            )
            lo = hi + timedelta(days=1)
        return bars
