"""Read-only DhanHQ v2 live market feed: subscribe by security id, decode binary packets.

Layout follows dhanhq.co/docs/v2 live-market-feed as given in the task brief; the docs were not
re-read and no real frame has been captured yet, so every byte offset below is UNVERIFIED.
Check one live frame against parse_frame before trusting the numbers.

The access token travels in the URL. The URL is built inside one call, never stored, logged or
put in an error; library errors become FeedError carrying only a reason word and a code.
Pings: websockets answers server PING frames with PONG inside its protocol layer
(websockets/protocol.py, PING branch of recv_frame), so the 40 s no-pong close cannot fire
while the connection's reader thread runs.
"""

import json
import logging
import struct
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from websockets.exceptions import ConnectionClosed, InvalidHandshake, WebSocketException
from websockets.sync.client import connect

from axiom_data.vendors.dhan import TokenProvider

FEED_URL = "wss://api-feed.dhan.co"
MODES = {"ticker": 15, "quote": 17, "full": 21}
PER_MESSAGE, PER_CONNECTION = 100, 5000
STALE_S = 30.0
BACKOFF_CAP_S = 60.0
FINAL_CODES = frozenset({805, 806, 808})  # too many connections, no data plan, auth failed
TOKEN_CODES = frozenset({807, 809})  # token expired, token invalid

# websockets DEBUG-logs the request path, which holds the token; keep its logger above DEBUG.
_WS_LOG = logging.getLogger(f"{__name__}.websockets")
_WS_LOG.setLevel(logging.WARNING)

_HEADER = struct.Struct("<BhBi")  # code, message length, exchange segment, security id
_TICKER = struct.Struct("<fi")
_QUOTE = struct.Struct("<fhifiiiffff")
_FULL = struct.Struct("<fhifiiiiiiffff")
_DEPTH = struct.Struct("<iihhff")
_OI = struct.Struct("<i")
_PREV = struct.Struct("<fi")
_DISCONNECT = struct.Struct("<h")


@dataclass(frozen=True, slots=True)
class Ticker:
    segment: int
    security_id: int
    ltp: float
    ltt: int  # epoch seconds as sent


@dataclass(frozen=True, slots=True)
class Quote:
    segment: int
    security_id: int
    ltp: float
    last_qty: int
    ltt: int
    atp: float
    volume: int
    sell_qty: int
    buy_qty: int
    open: float
    close: float
    high: float
    low: float


@dataclass(frozen=True, slots=True)
class Depth:
    bid_qty: int
    ask_qty: int
    bid_orders: int
    ask_orders: int
    bid_price: float
    ask_price: float


@dataclass(frozen=True, slots=True)
class Full(Quote):
    oi: int
    oi_high: int
    oi_low: int
    depth: tuple[Depth, ...]


@dataclass(frozen=True, slots=True)
class OpenInterest:
    segment: int
    security_id: int
    oi: int


@dataclass(frozen=True, slots=True)
class PrevClose:
    segment: int
    security_id: int
    prev_close: float
    prev_oi: int


@dataclass(frozen=True, slots=True)
class Disconnect:
    segment: int
    security_id: int
    reason: int


Packet = Ticker | Quote | Full | OpenInterest | PrevClose | Disconnect


def _packet(code: int, seg: int, sid: int, data: bytes, at: int) -> Packet | None:
    if code == 2:
        return Ticker(seg, sid, *_TICKER.unpack_from(data, at))
    if code == 4:
        return Quote(seg, sid, *_QUOTE.unpack_from(data, at))
    if code == 5:
        return OpenInterest(seg, sid, *_OI.unpack_from(data, at))
    if code == 6:
        return PrevClose(seg, sid, *_PREV.unpack_from(data, at))
    if code == 8:
        ltp, lq, ltt, atp, vol, sq, bq, oi, oih, oil, o, c, h, lo = _FULL.unpack_from(data, at)
        start = at + _FULL.size
        depth = tuple(Depth(*_DEPTH.unpack_from(data, start + i * _DEPTH.size)) for i in range(5))
        return Full(seg, sid, ltp, lq, ltt, atp, vol, sq, bq, o, c, h, lo, oi, oih, oil, depth)
    if code == 50:
        return Disconnect(seg, sid, *_DISCONNECT.unpack_from(data, at))
    return None  # unknown packet code: skipped by its header length


def parse_frame(data: bytes) -> list[Packet]:
    """Every packet in one binary frame; a truncated or malformed tail is dropped."""
    out: list[Packet] = []
    pos = 0
    while pos + _HEADER.size <= len(data):
        code, length, seg, sid = _HEADER.unpack_from(data, pos)
        if length < _HEADER.size or pos + length > len(data):
            break  # message length counts the header (UNVERIFIED); a bad one ends the frame
        try:
            pkt = _packet(code, seg, sid, data[pos : pos + length], _HEADER.size)
        except struct.error:
            pkt = None  # declared length shorter than the layout for this code
        if pkt is not None:
            out.append(pkt)
        pos += length
    return out


class FeedState(StrEnum):
    CONNECTING = "connecting"
    LIVE = "live"
    STALE = "stale"
    BACKOFF = "backoff"
    WAIT_TOKEN = "wait_token"
    HALTED = "halted"


class FeedError(Exception):
    """A feed failure by reason word ("network", "handshake", "closed", "disconnect") and code."""

    def __init__(self, reason: str, code: int | None = None) -> None:
        super().__init__(f"dhan feed {reason}" + ("" if code is None else f" ({code})"))
        self.reason = reason
        self.code = code


@dataclass(frozen=True, slots=True)
class Status:
    state: FeedState
    code: int | None = None
    error: FeedError | None = None


Event = Packet | Status


class DhanFeed:
    """Blocking feed loop; run() emits packets and Status changes to one callback.

    Disconnect 805/806/808 halt for good (repeated 805s can get the account blocked).
    807/809 wait until the token provider returns a different token. Anything else backs off
    1 s, 2 s, 4 s ... capped at 60 s, reset once a session delivers data.
    """

    def __init__(
        self,
        tokens: TokenProvider,
        client_id: str,
        instruments: Sequence[tuple[str, int]],
        *,
        mode: Literal["ticker", "quote", "full"] = "full",
        base_url: str = FEED_URL,
        poll_s: float = 1.0,
    ) -> None:
        if len(instruments) > PER_CONNECTION:
            raise ValueError(f"at most {PER_CONNECTION} instruments per connection")
        self.tokens = tokens
        self.client_id = client_id
        self.instruments = list(instruments)
        self.request_code = MODES[mode]
        self.base_url = base_url
        self.poll_s = poll_s  # recv timeout and token-file poll interval
        self.sleep: Callable[[float], None] = time.sleep
        self.clock: Callable[[], float] = time.monotonic
        self.last_packet_at: float | None = None  # clock() of the last data packet

    def __repr__(self) -> str:
        return f"DhanFeed(instruments={len(self.instruments)}, request_code={self.request_code})"

    def subscribe_messages(self) -> Iterator[str]:
        for i in range(0, len(self.instruments), PER_MESSAGE):
            chunk = self.instruments[i : i + PER_MESSAGE]
            yield json.dumps(
                {
                    "RequestCode": self.request_code,
                    "InstrumentCount": len(chunk),
                    "InstrumentList": [
                        {"ExchangeSegment": seg, "SecurityId": str(sid)} for seg, sid in chunk
                    ],
                }
            )

    def run(self, on_event: Callable[[Event], None], stop: threading.Event) -> None:
        backoff = 1.0
        bad_token: str | None = None
        while not stop.is_set():
            try:
                token = self.tokens.token()
            except OSError:  # token file mid-rotation; look again next poll
                self.sleep(self.poll_s)
                continue
            if token == bad_token:
                self.sleep(self.poll_s)
                continue
            bad_token = None
            on_event(Status(FeedState.CONNECTING))
            code, error, got_data = self._session(token, on_event, stop)
            if code in FINAL_CODES:
                on_event(Status(FeedState.HALTED, code))
                return
            if code in TOKEN_CODES:
                bad_token = token
                on_event(Status(FeedState.WAIT_TOKEN, code))
                continue
            if stop.is_set():
                return
            if got_data:
                backoff = 1.0
            on_event(Status(FeedState.BACKOFF, code, error))
            self.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_CAP_S)

    def _session(
        self, token: str, on_event: Callable[[Event], None], stop: threading.Event
    ) -> tuple[int | None, FeedError | None, bool]:
        """One connection; returns (code, error, delivered data). Never raises library errors."""
        got_data = False
        reason: str
        code: int | None = None
        try:
            with connect(
                f"{self.base_url}?version=2&token={token}&clientId={self.client_id}&authType=2",
                logger=_WS_LOG,
                max_size=None,
            ) as ws:
                for msg in self.subscribe_messages():
                    ws.send(msg)
                self.last_packet_at = self.clock()
                live = False
                while not stop.is_set():
                    try:
                        data = ws.recv(timeout=self.poll_s)
                    except TimeoutError:
                        if live and self.clock() - self.last_packet_at >= STALE_S:
                            live = False
                            on_event(Status(FeedState.STALE))
                        continue
                    if isinstance(data, str):
                        continue
                    for pkt in parse_frame(data):
                        if isinstance(pkt, Disconnect):
                            if pkt.reason in FINAL_CODES | TOKEN_CODES:
                                return pkt.reason, None, got_data
                            return pkt.reason, FeedError("disconnect", pkt.reason), got_data
                        self.last_packet_at = self.clock()
                        if not live:
                            live = got_data = True
                            on_event(Status(FeedState.LIVE))
                        on_event(pkt)
                return None, None, got_data
        except ConnectionClosed as e:
            reason, code = "closed", (e.rcvd.code if e.rcvd else None)
        except InvalidHandshake:
            reason = "handshake"
        except (WebSocketException, OSError):
            reason = "network"
        # built outside the except block so no library exception rides along as __context__
        return code, FeedError(reason, code), got_data
