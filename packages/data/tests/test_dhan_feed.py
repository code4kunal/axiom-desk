"""Frames are built with struct from the documented Dhan v2 layout; the sockets are real.

Every connection runs against a local websockets server on 127.0.0.1, so drops, refusals and
disconnect packets travel the client's real I/O path. Only sleep and clock are injected.
"""

import json
import logging
import socket
import struct
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from axiom_data.vendors.dhan import TokenProvider
from axiom_data.vendors.dhan_feed import (
    DhanFeed,
    Disconnect,
    Event,
    FeedState,
    Full,
    OpenInterest,
    PrevClose,
    Quote,
    Status,
    Ticker,
    parse_frame,
)
from websockets.sync.server import ServerConnection, serve

TOKEN = "tok-fake-42xyz"  # fake, distinctive enough to grep for in errors
NFO = 2  # exchange segment byte for NSE_FNO


def header(code: int, length: int, sid: int, seg: int = NFO) -> bytes:
    return struct.pack("<BhBi", code, length, seg, sid)


def ticker(sid: int, ltp: float, ltt: int) -> bytes:
    return header(2, 16, sid) + struct.pack("<fi", ltp, ltt)


def oi(sid: int, value: int) -> bytes:
    return header(5, 12, sid) + struct.pack("<i", value)


def prev_close(sid: int, close: float, prev_oi: int) -> bytes:
    return header(6, 16, sid) + struct.pack("<fi", close, prev_oi)


def disconnect(reason: int) -> bytes:
    return header(50, 10, 0) + struct.pack("<h", reason)


def quote(sid: int) -> bytes:
    body = struct.pack(
        "<fhifiiiffff", 101.5, 75, 1_700_000_000, 100.25, 9000, 400, 500, 99, 98, 103, 97
    )
    return header(4, 50, sid) + body


def full(sid: int, ltp: float, oi_: int, volume: int, ltt: int) -> bytes:
    body = struct.pack(
        "<fhifiiiiiiffff", ltp, 50, ltt, 120.0, volume, 1000, 1200, oi_, oi_ + 10, oi_ - 10,
        118.0, 117.0, 125.0, 115.0,
    )  # fmt: skip
    depth = b"".join(
        struct.pack("<iihhff", 10 * (i + 1), 20 * (i + 1), i + 1, i + 2, 121.0 - i, 122.0 + i)
        for i in range(5)
    )
    return header(8, 162, sid) + body + depth


# --- parsing (float values below are exact in float32) ---------------------------


def test_full_packet_decodes_ltp_oi_volume_ltt() -> None:
    frame = full(49081, 121.5, 4_500_000, 812_345, 1_763_800_000)
    assert len(frame) == 162
    [pkt] = parse_frame(frame)
    assert isinstance(pkt, Full)
    assert (pkt.segment, pkt.security_id) == (NFO, 49081)
    assert pkt.ltp == 121.5
    assert pkt.oi == 4_500_000
    assert (pkt.oi_high, pkt.oi_low) == (4_500_010, 4_499_990)
    assert pkt.volume == 812_345
    assert pkt.ltt == 1_763_800_000
    assert (pkt.open, pkt.close, pkt.high, pkt.low) == (118.0, 117.0, 125.0, 115.0)
    assert len(pkt.depth) == 5
    assert pkt.depth[0].bid_qty == 10 and pkt.depth[4].ask_price == 126.0


def test_three_packets_in_one_frame_yield_three_events() -> None:
    pkts = parse_frame(ticker(1, 10.5, 7) + oi(2, 300) + prev_close(3, 99.5, 1234))
    assert pkts == [
        Ticker(NFO, 1, 10.5, 7),
        OpenInterest(NFO, 2, 300),
        PrevClose(NFO, 3, 99.5, 1234),
    ]


def test_quote_and_disconnect_decode_and_unknown_codes_skip() -> None:
    unknown = header(3, 12, 9) + b"\0\0\0\0"
    q, d = parse_frame(quote(7) + unknown + disconnect(807))
    assert isinstance(q, Quote) and not isinstance(q, Full)
    assert (q.ltp, q.last_qty, q.volume, q.buy_qty, q.low) == (101.5, 75, 9000, 500, 97)
    assert d == Disconnect(NFO, 0, 807)


def test_truncated_packet_is_dropped_not_misread() -> None:
    frame = ticker(1, 1.0, 1) + full(2, 1.0, 1, 1, 1)[:100]
    assert parse_frame(frame) == [Ticker(NFO, 1, 1.0, 1)]


# --- real local server -------------------------------------------------------


@dataclass
class Server:
    url: str
    paths: list[str] = field(default_factory=lambda: [])


@contextmanager
def local_server(script: Callable[[int, ServerConnection], None]) -> Generator[Server]:
    srv: list[Server] = []

    def handler(conn: ServerConnection) -> None:
        assert conn.request is not None
        srv[0].paths.append(conn.request.path)
        script(len(srv[0].paths), conn)

    with serve(handler, "127.0.0.1", 0, compression=None) as ws_server:
        srv.append(Server(f"ws://127.0.0.1:{ws_server.socket.getsockname()[1]}"))
        t = threading.Thread(target=ws_server.serve_forever, daemon=True)
        t.start()
        try:
            yield srv[0]
        finally:
            ws_server.shutdown()
            t.join(5)


def hold_open(conn: ServerConnection) -> None:
    for _ in conn:  # until the client closes
        pass


class Run:
    """Drives DhanFeed.run with a recording sleep that stops the loop after `max_sleeps`."""

    def __init__(self, feed: DhanFeed, max_sleeps: int = 20) -> None:
        self.feed, self.max_sleeps = feed, max_sleeps
        self.events: list[Event] = []
        self.sleeps: list[float] = []
        self.on_sleep: Callable[[int], None] = lambda n: None
        self.stop = threading.Event()
        feed.sleep = self._sleep

    def _sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.on_sleep(len(self.sleeps))
        if len(self.sleeps) >= self.max_sleeps:
            self.stop.set()

    def __call__(self) -> "Run":
        self.feed.run(self.events.append, self.stop)
        return self

    def statuses(self) -> list[Status]:
        return [e for e in self.events if isinstance(e, Status)]


def make_feed(
    base_url: str,
    tokens: TokenProvider | None = None,
    poll_s: float = 1.0,
    clock: Callable[[], float] | None = None,
) -> DhanFeed:
    tokens = tokens or TokenProvider(None, TOKEN)
    feed = DhanFeed(tokens, "1000000001", [("NSE_FNO", 49081)], base_url=base_url, poll_s=poll_s)
    if clock is not None:
        feed.clock = clock
    return feed


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_frames_flow_to_events_and_subscribe_is_sent() -> None:
    got: list[str] = []

    def script(n: int, conn: ServerConnection) -> None:
        got.append(str(conn.recv(timeout=5)))
        conn.send(ticker(1, 10.5, 7) + oi(2, 300) + prev_close(3, 99.5, 1234))

    with local_server(script) as srv:
        run = Run(make_feed(srv.url), max_sleeps=1)()
    assert f"token={TOKEN}" in srv.paths[0] and "version=2" in srv.paths[0]
    assert "clientId=1000000001" in srv.paths[0] and "authType=2" in srv.paths[0]
    assert json.loads(got[0]) == {
        "RequestCode": 21,
        "InstrumentCount": 1,
        "InstrumentList": [{"ExchangeSegment": "NSE_FNO", "SecurityId": "49081"}],
    }
    data = [e for e in run.events if not isinstance(e, Status)]
    assert [type(e) for e in data] == [Ticker, OpenInterest, PrevClose]
    states = [s.state for s in run.statuses()]
    assert states[:2] == [FeedState.CONNECTING, FeedState.LIVE]
    assert states[-1] == FeedState.BACKOFF


def test_subscriptions_chunk_at_100_and_cap_at_5000() -> None:
    tokens = TokenProvider(None, TOKEN)
    feed = DhanFeed(tokens, "c", [("NSE_FNO", i) for i in range(250)], mode="quote")
    msgs = [json.loads(m) for m in feed.subscribe_messages()]
    assert [m["InstrumentCount"] for m in msgs] == [100, 100, 50]
    assert {m["RequestCode"] for m in msgs} == {17}
    with pytest.raises(ValueError):
        DhanFeed(tokens, "c", [("NSE_FNO", i) for i in range(5001)])


def test_807_waits_for_token_file_change_before_reconnecting(tmp_path: Path) -> None:
    token_file = tmp_path / "dhan.token"
    token_file.write_text("old-token\n")

    def script(n: int, conn: ServerConnection) -> None:
        conn.send(disconnect(807) if n == 1 else disconnect(805))
        hold_open(conn)

    with local_server(script) as srv:
        run = Run(make_feed(srv.url, TokenProvider(token_file, None), poll_s=0.01))
        seen_at_poll: list[int] = []

        def on_sleep(n: int) -> None:
            seen_at_poll.append(len(srv.paths))
            if n == 3:
                token_file.write_text("new-token-longer\n")

        run.on_sleep = on_sleep
        run()
    assert seen_at_poll == [1, 1, 1]  # three polls, no new connection while the token is stale
    assert run.sleeps == [0.01, 0.01, 0.01]
    assert len(srv.paths) == 2
    assert "token=old-token" in srv.paths[0] and "token=new-token-longer" in srv.paths[1]
    states = [(s.state, s.code) for s in run.statuses()]
    assert (FeedState.WAIT_TOKEN, 807) in states
    assert states[-1] == (FeedState.HALTED, 805)


def test_805_halts_once_and_never_reconnects() -> None:
    def script(n: int, conn: ServerConnection) -> None:
        conn.send(disconnect(805))
        hold_open(conn)

    with local_server(script) as srv:
        run = Run(make_feed(srv.url), max_sleeps=5)()
    halts = [s for s in run.statuses() if s.state is FeedState.HALTED]
    assert halts == [Status(FeedState.HALTED, 805)]
    assert len(srv.paths) == 1
    assert run.sleeps == []


@pytest.mark.parametrize("reason", [806, 808])
def test_other_final_codes_halt(reason: int) -> None:
    def script(n: int, conn: ServerConnection) -> None:
        conn.send(disconnect(reason))
        hold_open(conn)

    with local_server(script) as srv:
        run = Run(make_feed(srv.url), max_sleeps=5)()
    assert run.statuses()[-1] == Status(FeedState.HALTED, reason)
    assert len(srv.paths) == 1


def test_dropped_connections_back_off_doubling_to_60s_cap() -> None:
    with local_server(lambda n, conn: None) as srv:  # accept, then close at once
        run = Run(make_feed(srv.url), max_sleeps=9)()
    assert run.sleeps == [1, 2, 4, 8, 16, 32, 60, 60, 60]
    assert len(srv.paths) == 9
    assert all(s.state is not FeedState.LIVE for s in run.statuses())


def test_backoff_resets_after_live_data() -> None:
    def script(n: int, conn: ServerConnection) -> None:
        if n == 3:
            conn.recv(timeout=5)  # the subscribe; Dhan streams only after it
            conn.send(ticker(1, 1.0, 1))

    with local_server(script) as srv:
        run = Run(make_feed(srv.url), max_sleeps=4)()
    assert run.sleeps == [1, 2, 1, 2]


def test_closed_port_goes_to_backoff_not_crash() -> None:
    run = Run(make_feed(f"ws://127.0.0.1:{free_port()}"), max_sleeps=2)()
    backoffs = [s for s in run.statuses() if s.state is FeedState.BACKOFF]
    assert len(backoffs) == 2
    assert backoffs[0].error is not None and backoffs[0].error.reason == "network"
    assert run.sleeps == [1, 2]


def test_stale_after_30s_without_packets_then_live_again() -> None:
    now = [0.0]
    resume = threading.Event()

    def script(n: int, conn: ServerConnection) -> None:
        conn.send(ticker(1, 1.0, 1))
        resume.wait(5)
        conn.send(ticker(1, 2.0, 2))
        hold_open(conn)

    with local_server(script) as srv:
        feed = make_feed(srv.url, poll_s=0.01, clock=lambda: now[0])
        stop = threading.Event()
        seen: list[FeedState] = []

        def on_event(e: Event) -> None:
            if isinstance(e, Ticker) and e.ltt == 1:
                now[0] = 31.0  # the next recv timeout sees 31 s of silence
            if isinstance(e, Status):
                seen.append(e.state)
                if e.state is FeedState.STALE:
                    resume.set()
                if seen.count(FeedState.LIVE) == 2:
                    stop.set()

        feed.run(on_event, stop)
    assert seen == [FeedState.CONNECTING, FeedState.LIVE, FeedState.STALE, FeedState.LIVE]
    assert feed.last_packet_at == 31.0


# --- the token never leaks ---------------------------------------------------


def _assert_clean(run: Run) -> None:
    errors = [s.error for s in run.statuses() if s.error is not None]
    assert errors, "expected at least one feed error"
    for text in [str(e) for e in errors] + [repr(e) for e in errors] + [repr(run.events)]:
        assert TOKEN not in text
        assert "token=" not in text
    assert TOKEN not in repr(run.feed)


def test_refused_port_error_has_no_token() -> None:
    _assert_clean(Run(make_feed(f"ws://127.0.0.1:{free_port()}"), max_sleeps=1)())


def test_server_closing_mid_frame_error_has_no_token() -> None:
    def script(n: int, conn: ServerConnection) -> None:
        # binary frame header announcing 100 bytes, then 10 bytes and a hard close
        conn.socket.sendall(b"\x82\x64" + b"x" * 10)
        conn.socket.shutdown(socket.SHUT_RDWR)

    with local_server(script) as srv:
        run = Run(make_feed(srv.url), max_sleeps=1)()
    assert run.statuses()[-1].state is FeedState.BACKOFF
    _assert_clean(run)


def test_handshake_rejected_error_has_no_token() -> None:
    with socket.socket() as lsock:
        lsock.bind(("127.0.0.1", 0))
        lsock.listen()
        port = lsock.getsockname()[1]

        def http_401() -> None:
            conn, _ = lsock.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")

        t = threading.Thread(target=http_401, daemon=True)
        t.start()
        run = Run(make_feed(f"ws://127.0.0.1:{port}"), max_sleeps=1)()
        t.join(5)
    last = run.statuses()[-1]
    assert last.error is not None and last.error.reason == "handshake"
    _assert_clean(run)


def test_debug_logging_never_shows_the_token(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with local_server(lambda n, conn: conn.send(ticker(1, 1.0, 1))) as srv:
        Run(make_feed(srv.url), max_sleeps=1)()
    client = [r for r in caplog.records if not r.name.startswith("websockets.server")]
    assert all(TOKEN not in r.getMessage() for r in client)
