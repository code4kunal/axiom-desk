import json
import threading
import time as clock
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from axiom_data.nse_calendar import is_trading_day
from axiom_data.vendors.dhan import Bar, Chain, DhanError, Leg, Side
from axiom_data.vendors.dhan_feed import Full, PrevClose, Ticker
from axiom_data.vendors.dhan_master import Contract
from axiom_data.vendors.nse_participant import FetchResult, FetchStatus
from axiom_monitor.config import Config, Underlying
from axiom_monitor.runtime import Runtime
from axiom_monitor.server import make_handler
from axiom_monitor.tick import IST
from axiom_options.guards import Limits

GOLDEN = Path(__file__).parents[3] / "specs" / "quant" / "golden" / "surface" / "ssvi_chains.json"
CASE: dict[str, Any] = json.loads(GOLDEN.read_text())["cases"][0]  # forward 24150
TODAY = date(2026, 11, 23)  # Monday, a trading day
HOLIDAY = date(2026, 11, 24)  # Guru Nanak Jayanti
EXPIRY = date(2026, 11, 26)
NEAR, NEXT = 35001, 35002
CONTRACTS = {
    NEAR: Contract(NEAR, "NIFTY", "FUT", EXPIRY, None, None, 75),
    NEXT: Contract(NEXT, "NIFTY", "FUT", date(2026, 12, 31), None, None, 75),
}
FAKE_TOK = "tk-fake-77"  # under 16 chars: stays clear of the secret scan
FAKE_CID = "cid-fake-55"


def at(h: int, m: int, s: int = 0, day: date = TODAY) -> datetime:
    return datetime.combine(day, time(h, m, s), IST)


def sid(strike: float, name: str) -> int:
    i = [q["strike"] for q in CASE["quotes"]].index(strike)
    return 1000 + 2 * i + (0 if name == "CE" else 1)


def golden_chain(put_oi_scale: float = 1.0) -> Chain:
    strikes: dict[float, dict[str, Side]] = {}
    for i, q in enumerate(CASE["quotes"]):
        sides: dict[str, Side] = {}
        for j, (name, mid) in enumerate((("CE", q["call_mid"]), ("PE", q["put_mid"]))):
            half = max(0.025, mid * 0.002)
            oi = (1000.0 + i) * (put_oi_scale if name == "PE" else 1.0)
            sides[name] = Side(
                1000 + 2 * i + j, mid - half, mid + half, mid, mid, oi, oi, 5000.0, 13.0, 0.0
            )
        strikes[q["strike"]] = sides
    return Chain(spot=CASE["forward"] - 5, strikes=strikes)


def spot_bars(start: date, end: date, until: datetime) -> list[Bar]:
    out: list[Bar] = []
    day = start
    k = 0
    while day <= end:
        if is_trading_day(day):
            t = datetime.combine(day, time(9, 15), IST)
            while t.time() < time(15, 30) and t + timedelta(minutes=5) <= until:
                px = 24000 + 150 * ((k // 40) % 2) + (k % 7)  # slow swings: both lines move
                if t.time() == time(9, 20):
                    px = 24145.0  # the 09:20 open sits at the golden chain's ATM
                out.append(Bar(t, px, px + 5, px - 5, px + 1, 0.0))
                t += timedelta(minutes=5)
                k += 1
        day += timedelta(days=1)
    return out


class Fake:
    """Dhan REST stand-in; records history calls so a bar refill is observable."""

    def __init__(self) -> None:
        self.legs = [
            Leg(sid(24150.0, "PE"), "NIFTY-Nov2026-24150-PE", "NSE_FNO", -75, "PE", 24150.0, EXPIRY,
                0.0, -100.0),
        ]  # fmt: skip
        self.fail_positions: str | None = None
        self.put_oi_scale = 1.0
        self.boom = False
        self.until = at(10, 0)
        self.intraday_calls: list[tuple[int, date, date]] = []
        self.option_open = {sid(24150.0, "CE"): 150.0, sid(24150.0, "PE"): 160.0}

    def positions(self) -> list[Leg]:
        if self.fail_positions is not None:
            raise DhanError(401, "/positions", self.fail_positions)
        return self.legs

    def expiries(self, scrip: int, seg: str) -> list[date]:
        return [EXPIRY, EXPIRY + timedelta(days=7)]

    def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain:
        if self.boom:
            raise ZeroDivisionError("a defect inside the compute pass")
        return golden_chain(self.put_oi_scale)

    def daily_closes(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[float]:
        return [24000 * (1.001 if i % 2 else 0.999) for i in range(30)]

    def daily_bars(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        days = [start + timedelta(days=i) for i in range((end - start).days)]
        return [
            Bar(
                datetime.combine(d, time(9, 15), IST), 20000 + i, 20010 + i, 19990 + i, 20005 + i, 0
            )
            for i, d in enumerate(d for d in days if d.weekday() < 5)
        ]

    def intraday_5m(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        self.intraday_calls.append((security_id, start, end))
        if security_id in self.option_open:
            px = self.option_open[security_id]
            return [Bar(at(9, 20, day=end), px, px + 2, px - 2, px - 1, 10.0)]
        return spot_bars(start, end, self.until)


def cfg(tmp_path: Path, **over: Any) -> Config:
    base = Config(
        0.065,
        (Underlying("NIFTY", 13, "IDX_I", "INDEX", 50.0, True),),
        Limits(25_000.0, 1.0, 5.0),  # delta limit 1: the short put opens a delta guard
        0.2,
        state_file=tmp_path / "state.json",
    )
    return replace(base, **over)


def no_participant(day: date) -> FetchResult:
    return FetchResult(FetchStatus.LATE, None)


def make(
    tmp_path: Path, fake: Fake, now: datetime, wall: list[datetime] | None = None, **over: Any
) -> Runtime:
    clockbox = wall if wall is not None else [now]
    rt = Runtime(
        fake,
        cfg(tmp_path, **over),
        contracts=CONTRACTS,
        participant=no_participant,
        wall=lambda: clockbox[0],
    )
    fake.until = now
    rt.start(now)
    return rt


def feed_prices(rt: Runtime, spot: float = 24145.0) -> None:
    rt.on_event(Ticker(0, 13, spot, 0))
    for s, px, oi in ((NEAR, spot + 60, 12_000_000), (NEXT, spot + 200, 3_000_000)):
        rt.on_event(PrevClose(2, s, px - 20, oi - 100_000))
        rt.on_event(Full(2, s, px, 75, 0, px, 1000, 0, 0, px, px, px, px, oi, oi, oi, ()))


def send(rt: Runtime, t: datetime, px: float) -> None:
    rt.wall = lambda: t
    rt.on_event(Ticker(0, 13, px, 0))


def statuses(items: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [i for i in items if i["kind"] == "status" and i["status"] == kind]


# --- outbox drain and persistence -------------------------------------------------------


def test_cursor_drops_acknowledged_items_and_a_repeated_cursor_resends(tmp_path: Path) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(10, 0))
    feed_prices(rt)
    rt.step(at(10, 0))
    first = rt.drain(0)
    seqs = [i["seq"] for i in first["items"]]
    assert seqs and {i["kind"] for i in first["items"]} == {"alert"}
    assert rt.drain(0)["items"] == first["items"]  # Telegram failed: same cursor, same items
    fake.legs = []  # the guard clears: one new item
    rt.step(at(10, 0, 5))
    second = rt.drain(first["last_seq"])
    assert second["items"] and not {i["seq"] for i in second["items"]} & set(seqs)
    assert rt.drain(0)["items"] == second["items"]  # acknowledged items are gone for good
    assert rt.drain(first["last_seq"])["items"] == second["items"]


def test_restart_resends_only_unacknowledged_items(tmp_path: Path) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(10, 0))
    rt.step(at(10, 0))
    acked = rt.drain(0)
    rt.drain(acked["last_seq"])
    fake.legs = []
    rt.step(at(10, 0, 5))
    pending = rt.drain(acked["last_seq"])  # returned, never acknowledged
    assert pending["items"]
    rt2 = make(tmp_path, fake, at(10, 1))
    again = rt2.drain(acked["last_seq"])
    assert again["items"] == pending["items"]
    assert not {i["seq"] for i in again["items"]} & {i["seq"] for i in acked["items"]}
    assert rt2.drain(0)["items"] == pending["items"]  # nothing acknowledged comes back


def test_restart_from_state_file_resends_nothing_and_keeps_the_reference(tmp_path: Path) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(9, 10))
    rt.wall = lambda: at(9, 20)
    feed_prices(rt)
    rt.step(at(9, 20))
    ref = rt.state()["snapshot"]["straddle_ref"]
    assert ref["strike"] == 24150.0 and ref["basis"] == "mid"
    assert ref["premium"] == pytest.approx(2 * 160.40971913901404, abs=0.01)
    # one bar for the silent baseline, then PCR jumps and one insight fires
    for minute in range(20, 31):
        if minute == 26:
            fake.put_oi_scale = 2.0
        send(rt, at(9, minute), 24145.0 + minute)
        rt.step(at(9, minute, 20))
    items = rt.drain(0)["items"]
    assert [i["rule_id"] for i in items if i.get("rule_id") == "pcr_oi"] == ["pcr_oi"]
    alerts = [i for i in items if i["kind"] == "alert"]
    assert alerts
    rt.drain(max(i["seq"] for i in items))

    rt2 = make(tmp_path, fake, at(9, 31))
    assert rt2.state()["snapshot"]["straddle_ref"] == ref
    fake.put_oi_scale = 1.0  # PCR falls back inside the band after the hold
    for minute in range(31, 52):
        send(rt2, at(9, minute), 24145.0 + minute)
        rt2.step(at(9, minute, 20))
    after = rt2.drain(0)["items"]
    assert not [i for i in after if i["kind"] == "alert"]  # guard state survived: no re-open
    texts = [i["text"] for i in after if i.get("rule_id") == "pcr_oi"]
    assert len(texts) == 1 and texts[0].startswith("Put-call ratio by OI is back inside")


def test_state_never_drains_the_outbox(tmp_path: Path) -> None:
    rt = make(tmp_path, Fake(), at(10, 0))
    rt.step(at(10, 0))
    items = rt.drain(None)["items"]
    assert items
    for _ in range(25):
        rt.state()
    assert rt.drain(0)["items"] == items


# --- market numbers, staleness, sleep, calendar -----------------------------------------


def test_positions_failure_keeps_market_numbers_and_turns_book_and_guards_off(
    tmp_path: Path,
) -> None:
    fake = Fake()
    fake.fail_positions = "Invalid token"
    rt = make(tmp_path, fake, at(10, 0))
    feed_prices(rt)
    rt.step(at(10, 0))
    snap = rt.state()["snapshot"]
    m = snap["market"]
    assert m["straddle"]["strike"] == 24150.0 and m["straddle"]["premium"] > 0
    assert m["pcr"]["oi"] == pytest.approx(1.0) and m["max_pain"] is not None
    assert m["basis"]["points"] == pytest.approx(60.0)
    assert m["buildup"]["label"]
    assert snap["trend"]["5m"]["fast"] is not None and snap["trend"]["5m"]["slow"] is not None
    assert snap["trend"]["daily"]["fast"] is not None
    assert snap["book"] == "off" and snap["guards"] == "off"
    assert any("book numbers and guards are off" in e for e in snap["errors"])
    assert rt.drain(0)["items"] == []  # no guard fired or cleared on a blind pass


def test_no_packet_for_30s_in_session_gives_one_stale_message_and_a_packet_clears_it(
    tmp_path: Path,
) -> None:
    wall = [at(10, 0)]
    rt = make(tmp_path, Fake(), at(10, 0), wall)
    feed_prices(rt)
    for s in (20, 31, 40, 50, 59):
        rt.step(at(10, 0, s))
    items = rt.drain(0)["items"]
    stale = statuses(items, "feed_stale")
    assert len(stale) == 1 and "off until it clears" in stale[0]["text"]
    assert rt.state()["snapshot"]["off"] == "feed_stale"
    wall[0] = at(10, 1, 5)
    rt.on_event(Ticker(0, 13, 24150.0, 0))
    rt.step(at(10, 1, 6))
    items = rt.drain(0)["items"]
    assert len(statuses(items, "feed_stale")) == 1 and statuses(items, "feed_back")
    assert rt.state()["snapshot"]["off"] is None


def test_no_stale_message_outside_session(tmp_path: Path) -> None:
    rt = make(tmp_path, Fake(), at(16, 0))
    rt.step(at(16, 5))
    assert statuses(rt.drain(0)["items"], "feed_stale") == []


def test_clock_jump_gives_one_asleep_message_and_a_bar_fill(tmp_path: Path) -> None:
    fake = Fake()
    wall = [at(10, 0)]
    rt = make(tmp_path, fake, at(10, 0), wall)
    rt.step(at(10, 0))
    calls = len(fake.intraday_calls)
    wall[0] = at(10, 20)
    fake.until = at(10, 20)
    rt.step(at(10, 20))
    rt.step(at(10, 20, 5))
    wake = statuses(rt.drain(0)["items"], "wake")
    assert len(wake) == 1 and "asleep from 10:00 to 10:20" in wake[0]["text"]
    assert any(c[0] == 13 and c[2] == TODAY for c in fake.intraday_calls[calls:])
    opens = [b["t"] for b in rt.state()["bars_5m"]]
    assert at(10, 15).isoformat() in opens  # refilled from history


def test_holiday_builds_no_bars_and_sends_no_insights(tmp_path: Path) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(10, 0, day=HOLIDAY))
    for minute in range(0, 30, 2):
        send(rt, at(10, minute, day=HOLIDAY), 24145.0 + minute)
        rt.step(at(10, minute, 30, day=HOLIDAY))
    bars = rt.state()["bars_5m"]
    assert bars and not [b for b in bars if b["t"].startswith(HOLIDAY.isoformat())]
    assert [i for i in rt.drain(0)["items"] if i["kind"] == "insight"] == []
    assert rt.insights.to_json() == "{}"  # nothing evaluated, not even a baseline
    assert rt.state()["snapshot"]["session"] == "holiday"


def test_trading_day_builds_bars_from_the_feed(tmp_path: Path) -> None:
    rt = make(tmp_path, Fake(), at(10, 0))
    for minute in range(0, 12, 2):
        send(rt, at(10, minute), 24145.0 + minute)
        rt.step(at(10, minute, 20))
    built = [b for b in rt.state()["bars_5m"] if b["t"] >= at(10, 0).isoformat()]
    assert [b["t"] for b in built] == [at(10, 0).isoformat(), at(10, 5).isoformat()]
    assert built[0]["o"] == 24145.0 and built[0]["c"] == 24149.0
    assert rt.insights.to_json() != "{}"


def test_late_start_takes_a_trade_based_reference_from_0920_history(tmp_path: Path) -> None:
    rt = make(tmp_path, Fake(), at(11, 0))
    rt.step(at(11, 0))
    ref = rt.state()["snapshot"]["straddle_ref"]
    assert ref == {
        "day": TODAY.isoformat(),
        "expiry": EXPIRY.isoformat(),
        "strike": 24150.0,
        "premium": 310.0,
        "basis": "trade-based reference",
    }
    locked = rt.state()["snapshot"]["market"]["locked_straddle"]
    assert locked["strike"] == 24150.0 and locked["basis"] == "trade-based reference"


def test_state_serves_four_sessions_of_bars_daily_bars_and_both_kalman_lines(
    tmp_path: Path,
) -> None:
    rt = make(tmp_path, Fake(), at(10, 0))
    rt.step(at(10, 0))
    st = rt.state()
    days = {b["t"][:10] for b in st["bars_5m"]}
    assert len(days) == 4 and TODAY.isoformat() in days
    for tf, bars in (("5m", st["bars_5m"]), ("daily", st["bars_daily"])):
        k = st["kalman"][tf]
        assert len(k["fast"]) == len(k["slow"]) == len(bars)
        assert k["fast"][-1] is not None and k["slow"][-1] is not None
    assert len(st["bars_daily"]) >= 600
    assert st["snapshot"]["trend"]["5m"]["label"] == "not backtested"


def test_feed_codes_each_give_one_named_message(tmp_path: Path) -> None:
    from axiom_data.vendors.dhan_feed import FeedState, Status

    rt = make(tmp_path, Fake(), at(10, 0))
    for code, kind, words in (
        (807, "token_expired", "token expired"),
        (806, "subscription_lapsed", "subscription lapsed"),
        (805, "feed_halted", "805"),
        (808, "feed_halted", "808"),
    ):
        state = FeedState.WAIT_TOKEN if code == 807 else FeedState.HALTED
        rt.on_event(Status(state, code))
        rt.step(at(10, 0, 1))
        rt.step(at(10, 0, 2))
        got = statuses(rt.drain(0)["items"], kind)
        assert got and words in got[-1]["text"] and "off until" in got[-1]["text"]
        rt.drain(rt.drain(0)["last_seq"])
        rt.on_event(Ticker(0, 13, 24145.0, 0))
        rt.on_event(Status(FeedState.LIVE))
        rt.step(at(10, 0, 3))
        rt.drain(rt.drain(0)["last_seq"])


# --- participant OI ---------------------------------------------------------------------


def participant_rows(fii_fut_long: int) -> Any:
    from axiom_data.vendors.nse_participant import PARTICIPANTS, ParticipantRow

    def row(long: int) -> ParticipantRow:
        return ParticipantRow(long, 100_000, 0, 0, 50_000, 40_000, 30_000, 20_000, 0, 0, 0, 0, 0, 0)

    return {p: row(fii_fut_long if p == "FII" else 100_000) for p in (*PARTICIPANTS, "TOTAL")}


def test_participant_oi_reported_in_the_evening_with_its_as_of_date(tmp_path: Path) -> None:
    fetched: list[date] = []

    def fetch(day: date) -> FetchResult:
        fetched.append(day)
        if day == TODAY and len([d for d in fetched if d == TODAY]) == 1:
            return FetchResult(FetchStatus.LATE, None)  # not published at 19:00
        return FetchResult(FetchStatus.OK, participant_rows(150_000 if day == TODAY else 100_000))

    fake = Fake()
    rt = Runtime(
        fake, cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: at(19, 0)
    )
    rt.start(at(19, 0))
    rt.step(at(19, 0))
    assert rt.state()["snapshot"]["participant"]["status"] == "late"
    rt.step(at(19, 5))  # inside the 10-minute spacing: no fetch
    assert fetched.count(TODAY) == 1
    rt.step(at(19, 10))
    items = [i for i in rt.drain(0)["items"] if i["kind"] == "participant"]
    assert len(items) == 1
    assert (
        "as of 2026-11-23" in items[0]["text"]
        and "FII net index futures +50,000" in (items[0]["text"])
    )
    rt.step(at(19, 30))
    assert len([i for i in rt.drain(0)["items"] if i["kind"] == "participant"]) == 1


def test_participant_fetch_skips_holidays_and_reports_late_after_the_window(
    tmp_path: Path,
) -> None:
    fetched: list[date] = []

    def fetch(day: date) -> FetchResult:
        fetched.append(day)
        return FetchResult(FetchStatus.LATE, None)

    fake = Fake()
    rt = Runtime(
        fake, cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: at(19, 0)
    )
    rt.start(at(19, 0, day=HOLIDAY))
    rt.step(at(19, 0, day=HOLIDAY))
    rt.step(at(19, 1, day=HOLIDAY))
    assert HOLIDAY not in fetched
    assert [i for i in rt.drain(0)["items"] if i["kind"] in ("participant", "status")] == []
    rt2 = Runtime(fake, cfg(tmp_path), contracts=CONTRACTS, participant=fetch)
    rt2.start(at(21, 55))
    rt2.step(at(21, 55))
    rt2.step(at(22, 5))
    rt2.step(at(22, 20))
    late = statuses(rt2.drain(0)["items"], "participant_late")
    assert len(late) == 1 and "2026-11-23" in late[0]["text"]


# --- real HTTP server -------------------------------------------------------------------


@pytest.fixture
def serve() -> Iterator[Any]:
    servers: list[ThreadingHTTPServer] = []

    def start(rt: Runtime, key: str = "k3y", secrets: tuple[str, ...] = ()) -> str:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rt, key, lambda: list(secrets)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for s in servers:
        s.shutdown()


def get(url: str, key: str = "k3y") -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"X-Monitor-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_tick_drains_by_cursor_and_state_never_drains(tmp_path: Path, serve: Any) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(10, 0), pass_s=0.02, loop_stale_s=2.0)
    stop = threading.Event()
    loop = rt.start_loop(stop)
    url = serve(rt)
    try:
        deadline = clock.monotonic() + 5
        body: dict[str, Any] = {"items": []}
        while not body["items"] and clock.monotonic() < deadline:
            status, raw = get(url + "/tick?after=0")
            body = json.loads(raw)
            assert status == 200
        assert body["items"] and body["loop"]["alive"]
        for _ in range(20):
            assert get(url + "/state")[0] == 200
        assert json.loads(get(url + "/tick?after=0")[1])["items"] == body["items"]
        assert json.loads(get(url + f"/tick?after={body['last_seq']}")[1])["items"] == []
        assert json.loads(get(url + "/tick?after=0")[1])["items"] == []  # acknowledged: dropped
        assert get(url + "/tick?after=x")[0] == 400
    finally:
        stop.set()
        loop.join(5)


def test_dead_compute_loop_makes_tick_fail_within_one_stale_interval(
    tmp_path: Path, serve: Any
) -> None:
    fake = Fake()
    rt = make(tmp_path, fake, at(10, 0), pass_s=0.02, loop_stale_s=0.5)
    stop = threading.Event()
    loop = rt.start_loop(stop)
    url = serve(rt)
    try:
        assert get(url + "/tick?after=0")[0] == 200
        fake.boom = True  # the next pass raises inside the real loop thread
        died = clock.monotonic()
        loop.join(5)
        assert not loop.is_alive()
        status, raw = get(url + "/tick?after=0")
        assert status == 503 and clock.monotonic() - died < 0.5 + 1.0
        assert "compute loop" in json.loads(raw)["error"]
        assert get(url + "/state")[0] == 200  # the last snapshot is still readable
    finally:
        stop.set()


def test_payloads_never_carry_the_token_or_client_id(tmp_path: Path, serve: Any) -> None:
    fake = Fake()
    fake.fail_positions = f"bad credentials {FAKE_TOK} for {FAKE_CID}"  # a server echoing them
    rt = make(tmp_path, fake, at(10, 0), pass_s=0.02)
    rt.step(at(10, 0))
    stop = threading.Event()
    loop = rt.start_loop(stop)
    url = serve(rt, secrets=(FAKE_TOK, FAKE_CID))
    try:
        for path in ("/tick?after=0", "/tick", "/state"):
            status, raw = get(url + path)
            assert status == 200
            text = raw.decode()
            assert FAKE_TOK not in text and FAKE_CID not in text
        assert "redacted" in get(url + "/state")[1].decode()  # the echo was there to scrub
    finally:
        stop.set()
        loop.join(5)


# --- n8n Code nodes, run in node --------------------------------------------------------

WORKFLOW = Path(__file__).parents[1] / "n8n-workflow.json"
HARNESS = """
const fs = require('fs');
const { alerts, ack, payloads } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const s = {};
const stat = () => s;
const sent = [];
for (const p of payloads) {
  const out = new Function('$input', '$getWorkflowStaticData', alerts)(
    { first: () => ({ json: p }) }, stat);
  sent.push(...out.map(o => o.json.text));
  // Telegram, then Ack, run only when Alerts emitted messages; here Telegram always succeeds
  if (out.length) new Function('$input', '$getWorkflowStaticData', ack)({ all: () => out }, stat);
}
console.log(JSON.stringify({ sent, cursor: s.cursor }));
"""


def code_nodes() -> dict[str, str]:
    wf: dict[str, Any] = json.loads(WORKFLOW.read_text())
    return {
        n["name"]: n["parameters"]["jsCode"] for n in wf["nodes"] if "jsCode" in n["parameters"]
    }


def test_n8n_code_nodes_send_each_insight_once_over_two_recorded_payloads(tmp_path: Path) -> None:
    import shutil
    import subprocess

    fake = Fake()
    rt = make(tmp_path, fake, at(9, 10))
    rt.wall = lambda: at(9, 20)
    feed_prices(rt)
    rt.step(at(9, 20))
    for minute in range(20, 31):
        if minute == 26:
            fake.put_oi_scale = 2.0
        send(rt, at(9, minute), 24145.0 + minute)
        rt.step(at(9, minute, 20))
    first = rt.drain(0)
    fake.put_oi_scale = 1.0
    for minute in range(31, 52):
        send(rt, at(9, minute), 24145.0 + minute)
        rt.step(at(9, minute, 20))
    second = rt.drain(0)  # recorded without an ack: it repeats every item of the first
    insights = [i["text"] for i in second["items"] if i["kind"] == "insight"]
    assert len(insights) >= 2 and {i["seq"] for i in first["items"]} < {
        i["seq"] for i in second["items"]
    }

    nodes = code_nodes()
    case = tmp_path / "case.json"
    case.write_text(
        json.dumps({"alerts": nodes["Alerts"], "ack": nodes["Ack"], "payloads": [first, second]})
    )
    script = tmp_path / "harness.js"
    script.write_text(HARNESS)
    node = shutil.which("node")
    assert node is not None, "node is needed to run the n8n Code nodes"
    run = subprocess.run([node, str(script), str(case)], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    for text in {i["text"] for i in second["items"]}:
        assert got["sent"].count(text) == 1, text
    assert got["cursor"] == second["last_seq"]


def test_n8n_summary_reads_state_and_ticks_carry_the_cursor() -> None:
    wf: dict[str, Any] = json.loads(WORKFLOW.read_text())
    by = {n["name"]: n for n in wf["nodes"]}
    assert by["State (EOD)"]["parameters"]["url"].endswith("/state")
    assert "after={{ $json.after }}" in by["Tick"]["parameters"]["url"]
    crons = {
        n["parameters"]["rule"]["interval"][0]["expression"]
        for n in wf["nodes"]
        if n["type"] == "n8n-nodes-base.scheduleTrigger"
    }
    assert crons == {"* 9-15 * * 1-5", "*/10 19-22 * * 1-5", "35 15 * * 1-5"}
    assert wf["connections"]["Telegram"]["main"][0][0]["node"] == "Ack"
    assert all(
        target["node"] != "Ack" for outs in wf["connections"]["Alerts"]["main"] for target in outs
    )


# --- insight bands and holds from monitor.json ------------------------------------------


def write_config(tmp_path: Path, insights: Any) -> Path:
    raw: dict[str, Any] = json.loads(
        (Path(__file__).parents[1] / "monitor.example.json").read_text()
    )
    raw["state_file"] = str(tmp_path / "state.json")
    raw["limits"]["max_abs_delta"] = 1.0
    raw["insights"] = insights
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "monitor.json"
    path.write_text(json.dumps(raw))
    return path


def pcr_jump(tmp_path: Path, config: Config) -> list[str]:
    fake = Fake()
    rt = Runtime(fake, config, contracts=CONTRACTS, participant=no_participant)
    fake.until = at(9, 10)
    rt.start(at(9, 10))
    rt.wall = lambda: at(9, 20)
    feed_prices(rt)
    rt.step(at(9, 20))
    for minute in range(20, 31):
        if minute == 26:
            fake.put_oi_scale = 2.0  # PCR by OI goes from 1.0 to 2.0
        send(rt, at(9, minute), 24145.0 + minute)
        rt.step(at(9, minute, 20))
    return [i["rule_id"] for i in rt.drain(0)["items"] if i.get("rule_id") == "pcr_oi"]


def test_config_band_override_changes_when_an_insight_fires(tmp_path: Path) -> None:
    from axiom_monitor.config import load

    default = load(write_config(tmp_path / "a", {}))
    assert pcr_jump(tmp_path / "a", default) == ["pcr_oi"]
    raised = load(write_config(tmp_path / "b", {"pcr_oi": {"hi_enter": 2.5, "hi_exit": 2.2}}))
    assert pcr_jump(tmp_path / "b", raised) == []  # 2.0 no longer clears the high band


def test_config_hold_override_is_applied(tmp_path: Path) -> None:
    from axiom_monitor.config import load

    cfg = load(write_config(tmp_path, {"vrp_sign": {"hold_minutes": 30}}))
    rules = {r.id: r for r in cfg.insight_rules}
    assert rules["vrp_sign"].hold == timedelta(minutes=30)
    assert rules["pcr_oi"].hold == timedelta(minutes=15)  # omitted rules keep the defaults


@pytest.mark.parametrize(
    ("insights", "words"),
    [
        ({"pcr_io": {"hold_minutes": 5}}, "unknown insight rule 'pcr_io'"),
        ({"pcr_oi": {"hi_entr": 1.5}}, "pcr_oi: unknown field 'hi_entr'"),
        ({"max_pain_shift": {"hi_enter": 1.0}}, "max_pain_shift has no band"),
        ({"pcr_oi": {"hi_enter": 1.0, "hi_exit": 1.2}}, "pcr_oi"),
    ],
)
def test_bad_insight_override_fails_config_load(tmp_path: Path, insights: Any, words: str) -> None:
    from axiom_monitor.config import load

    with pytest.raises(ValueError, match=words.replace("(", r"\(")):
        load(write_config(tmp_path, insights))


# --- feed off, error delivery, restarts, frozen prices, missed closes -------------------


@pytest.mark.parametrize("cause", ["feed_stale", "token_expired"])
def test_guards_and_insights_hold_while_the_feed_is_off_and_resume_after(
    tmp_path: Path, cause: str
) -> None:
    from axiom_data.vendors.dhan_feed import FeedState, Status

    fake = Fake()
    fake.legs = []  # guards clear before the outage
    wall = [at(10, 0)]
    rt = make(tmp_path, fake, at(10, 0), wall)
    feed_prices(rt)  # also opens the 10:00 spot bar, which closes at 10:05
    rt.step(at(10, 0))
    assert rt.drain(0)["items"] == [] and rt.insights.to_json() == "{}"
    if cause == "token_expired":
        rt.on_event(Status(FeedState.WAIT_TOKEN, 807))
        rt.step(at(10, 0, 1))
        assert rt.state()["snapshot"]["market"]["basis"] is None  # prices still seconds old
    fake.legs = Fake().legs  # a short put that breaches the delta limit: a guard would open
    for s in range(31, 400, 30):  # past 10:05: a new closed bar would move the insights
        rt.step(at(10, 0) + timedelta(seconds=s))
    snap = rt.state()["snapshot"]
    assert snap["off"] == cause and snap["guards"] == "off"
    items = rt.drain(0)["items"]
    assert [i for i in items if i["kind"] in ("alert", "insight")] == []
    assert rt.insights.to_json() == "{}"
    wall[0] = at(10, 7)
    if cause == "token_expired":
        rt.on_event(Status(FeedState.LIVE))
    rt.on_event(Ticker(0, 13, 24150.0, 0))
    rt.step(at(10, 7))
    items = rt.drain(0)["items"]
    assert statuses(items, "feed_back") and [i for i in items if i["kind"] == "alert"]
    assert rt.state()["snapshot"]["guards"] == "on"


def test_a_one_pass_error_reaches_the_outbox_once(tmp_path: Path) -> None:
    class NoDaily(Fake):
        def daily_bars(
            self, security_id: int, seg: str, instrument: str, start: date, end: date
        ) -> list[Bar]:
            raise DhanError(500, "/charts/historical", "upstream down")

    rt = make(tmp_path, NoDaily(), at(10, 0))
    for s in range(0, 30, 5):
        rt.step(at(10, 0, s))
    got = statuses(rt.drain(0)["items"], "error")
    assert len(got) == 1 and "daily history" in got[0]["text"]
    assert not any("daily history" in e for e in rt.state()["snapshot"]["errors"])


def test_a_one_pass_error_that_recurs_is_queued_once_a_day(tmp_path: Path) -> None:
    def down(day: date) -> FetchResult:
        raise OSError("nse unreachable")

    rt = Runtime(
        Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=down, wall=lambda: at(19, 0)
    )
    rt.start(at(19, 0))
    for m in (0, 10, 20):  # each pass is 10 minutes apart, so each one fetches and fails
        rt.step(at(19, m))
    got = [i for i in statuses(rt.drain(0)["items"], "error") if "participant OI" in i["text"]]
    assert len(got) == 1 and "nse unreachable" in got[0]["text"]


def test_restart_during_an_outage_neither_repeats_stale_nor_drops_back(tmp_path: Path) -> None:
    wall = [at(10, 0)]
    rt = make(tmp_path, Fake(), at(10, 0), wall)
    feed_prices(rt)
    for s in (0, 31):
        rt.step(at(10, 0, s))
    assert len(statuses(rt.drain(0)["items"], "feed_stale")) == 1
    rt.drain(rt.drain(0)["last_seq"])

    wall[0] = at(10, 2)
    rt2 = make(tmp_path, Fake(), at(10, 2), wall)
    for s in (0, 31, 45):  # the outage outlives the restart
        rt2.step(at(10, 2, s))
    items = rt2.drain(0)["items"]
    assert statuses(items, "feed_stale") == [] and statuses(items, "feed_back") == []
    assert rt2.state()["snapshot"]["off"] == "feed_stale"

    wall[0] = at(10, 3)
    rt3 = make(tmp_path, Fake(), at(10, 3), wall)
    rt3.on_event(Ticker(0, 13, 24150.0, 0))
    rt3.step(at(10, 3))
    assert len(statuses(rt3.drain(0)["items"], "feed_back")) == 1


def test_restart_after_the_participant_window_does_not_repeat_the_late_message(
    tmp_path: Path,
) -> None:
    def fetch(day: date) -> FetchResult:
        return FetchResult(FetchStatus.LATE, None)

    rt = Runtime(Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch)
    rt.start(at(22, 5))
    rt.step(at(22, 5))
    assert len(statuses(rt.drain(0)["items"], "participant_late")) == 1
    rt.drain(rt.drain(0)["last_seq"])
    rt2 = Runtime(Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch)
    rt2.start(at(22, 30))
    rt2.step(at(22, 30))
    assert statuses(rt2.drain(0)["items"], "participant_late") == []


def test_basis_and_buildup_blank_when_the_futures_price_is_older_than_the_stale_limit(
    tmp_path: Path,
) -> None:
    wall = [at(10, 0)]
    rt = make(tmp_path, Fake(), at(10, 0), wall)
    feed_prices(rt)
    rt.step(at(10, 0, 10))
    m = rt.state()["snapshot"]["market"]
    assert m["basis"]["age_s"] == 10.0 and m["buildup"]["age_s"] == 10.0
    wall[0] = at(10, 0, 45)
    rt.on_event(Ticker(0, 13, 24150.0, 0))  # spot keeps the feed alive; futures froze at 10:00
    rt.step(at(10, 0, 45))
    snap = rt.state()["snapshot"]
    assert snap["off"] is None
    assert snap["market"]["basis"] is None and snap["market"]["buildup"] is None
    assert any("45 s old" in e for e in snap["errors"])


def test_sleeping_over_the_close_still_adds_that_day_s_daily_bar(tmp_path: Path) -> None:
    fake = Fake()
    wall = [at(14, 50)]
    rt = make(tmp_path, fake, at(14, 50), wall)
    rt.step(at(14, 50))
    assert rt.daily[-1].ts.date() < TODAY
    later = date(2026, 11, 25)  # the lid opens two days later (the 24th is a holiday)
    fake.until = at(10, 0, day=later)
    send(rt, at(10, 0, day=later), 24145.0)
    rt.step(at(10, 0, day=later))
    assert rt.state()["snapshot"]["off"] is None
    days = [b["t"][:10] for b in rt.state()["bars_daily"]]
    assert days[-1] == TODAY.isoformat() and days.count(TODAY.isoformat()) == 1


def test_late_after_22_fetches_first_and_reports_a_file_that_is_out(tmp_path: Path) -> None:
    def fetch(day: date) -> FetchResult:
        return FetchResult(FetchStatus.OK, participant_rows(150_000 if day == TODAY else 100_000))

    rt = Runtime(
        Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: at(22, 30)
    )
    rt.start(at(22, 30))
    rt.step(at(22, 30))
    items = rt.drain(0)["items"]
    assert len([i for i in items if i["kind"] == "participant"]) == 1
    assert statuses(items, "participant_late") == []


def test_tick_never_serves_an_item_the_state_file_does_not_hold_yet(tmp_path: Path) -> None:
    seen: list[tuple[list[int], list[int]]] = []

    def fetch(day: date) -> FetchResult:  # runs mid-pass, after the wake message is queued
        served = [i["seq"] for i in rt.drain(None)["items"]]
        saved = [i["seq"] for i in json.loads((tmp_path / "state.json").read_text())["outbox"]]
        seen.append((served, saved))
        return FetchResult(FetchStatus.LATE, None)

    wall = [at(19, 0)]
    rt = Runtime(
        Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: wall[0]
    )
    rt.start(at(19, 0))
    rt.step(at(19, 0))
    wall[0] = at(19, 20)
    rt.step(at(19, 20))  # a wake: its message is pushed before the participant fetch
    assert len(statuses(rt.drain(0)["items"], "wake")) == 1
    for served, saved in seen:
        assert set(served) <= set(saved)


def test_refill_after_a_gap_replaces_the_cut_short_feed_bar(tmp_path: Path) -> None:
    fake = Fake()
    wall = [at(10, 0)]
    rt = make(tmp_path, fake, at(10, 0), wall)
    send(rt, at(10, 4), 30_000.0)  # one tick, then the laptop sleeps inside the bar
    rt.step(at(10, 4))
    wall[0] = at(10, 20)
    fake.until = at(10, 20)
    rt.step(at(10, 20))
    bar = next(b for b in rt.state()["bars_5m"] if b["t"] == at(10, 0).isoformat())
    _, start, end = fake.intraday_calls[-1]
    history = next(b for b in spot_bars(start, end, at(10, 20)) if b.ts == at(10, 0))
    assert bar["o"] == history.open and bar["h"] == history.high


def test_wake_and_token_renewal_give_the_feed_time_before_a_stale_message(
    tmp_path: Path,
) -> None:
    from axiom_data.vendors.dhan_feed import FeedState, Status

    wall = [at(10, 0)]
    rt = make(tmp_path, Fake(), at(10, 0), wall)
    feed_prices(rt)
    rt.step(at(10, 0))
    wall[0] = at(10, 20)
    rt.step(at(10, 20))  # a wake, 20 minutes after the last packet
    rt.step(at(10, 20, 5))
    assert statuses(rt.drain(0)["items"], "feed_stale") == []
    rt.step(at(10, 20, 31))  # the grace ends: a still-silent feed is stale
    got = rt.drain(0)
    assert len(statuses(got["items"], "feed_stale")) == 1

    wall[0] = at(10, 21)
    rt.on_event(Ticker(0, 13, 24150.0, 0))
    rt.on_event(Status(FeedState.WAIT_TOKEN, 807))
    for s in range(0, 181, 30):  # token expired for 3 minutes, passes closer than a wake
        wall[0] = at(10, 21) + timedelta(seconds=s)
        rt.step(wall[0])
    assert rt.state()["snapshot"]["off"] == "token_expired"
    rt.on_event(Status(FeedState.CONNECTING))  # a new token: the feed reconnects
    wall[0] = at(10, 24, 5)
    rt.step(wall[0])  # the last packet is 185 s old, the renewal 5 s
    assert statuses(rt.drain(got["last_seq"])["items"], "feed_stale") == []


def test_a_failed_chain_fetch_never_prices_the_straddle_off_the_last_chain(
    tmp_path: Path,
) -> None:
    class Flaky(Fake):
        down = False

        def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain:
            if self.down:
                raise DhanError(429, "/optionchain", "too many requests")
            return super().option_chain(scrip, seg, expiry)

    fake = Flaky()
    rt = make(tmp_path, fake, at(11, 0))
    rt.step(at(11, 0))
    assert rt.state()["snapshot"]["market"]["locked_straddle"] is not None
    fake.down = True
    rt.step(at(11, 0, 5))
    assert rt.state()["snapshot"]["market"].get("locked_straddle") is None


def test_a_stale_feed_held_past_the_close_still_closes_the_day_from_history(
    tmp_path: Path,
) -> None:
    fake = Fake()
    wall = [at(13, 0)]
    rt = make(tmp_path, fake, at(13, 0), wall, sleep_gap_s=1e9)  # no wake: only the close
    feed_prices(rt)
    rt.step(at(13, 0))
    wall[0] = at(13, 1)
    rt.step(at(13, 1))
    assert rt.state()["snapshot"]["off"] == "feed_stale"
    wall[0] = fake.until = at(15, 31)
    rt.step(at(15, 31))
    _, start, end = fake.intraday_calls[-1]
    last = next(b for b in spot_bars(start, end, at(15, 31)) if b.ts == at(15, 25))
    daily = rt.state()["bars_daily"][-1]
    assert daily["t"].startswith(TODAY.isoformat()) and daily["c"] == last.close


def test_one_failed_reference_fetch_is_retried_on_the_next_bar(tmp_path: Path) -> None:
    class Once(Fake):
        failed = False

        def intraday_5m(
            self, security_id: int, seg: str, instrument: str, start: date, end: date
        ) -> list[Bar]:
            if security_id in self.option_open and not self.failed:
                self.failed = True
                raise OSError("timed out")
            return super().intraday_5m(security_id, seg, instrument, start, end)

    rt = make(tmp_path, Once(), at(11, 0))
    rt.step(at(11, 0))
    assert rt.state()["snapshot"]["straddle_ref"] is None
    rt.step(at(11, 2))  # inside the retry spacing: no new call
    assert rt.state()["snapshot"]["straddle_ref"] is None
    rt.step(at(11, 5))
    assert rt.state()["snapshot"]["straddle_ref"]["premium"] == 310.0


def test_a_one_pass_error_never_shows_in_the_snapshot_errors(tmp_path: Path) -> None:
    class NoDaily(Fake):
        def daily_bars(
            self, security_id: int, seg: str, instrument: str, start: date, end: date
        ) -> list[Bar]:
            raise DhanError(500, "/charts/historical", "upstream down")

    rt = make(tmp_path, NoDaily(), at(10, 0))
    rt.step(at(10, 0))
    assert not any("daily history" in e for e in rt.state()["snapshot"]["errors"])
    assert len(statuses(rt.drain(0)["items"], "error")) == 1


def test_restart_after_the_participant_report_keeps_the_positioning_view(
    tmp_path: Path,
) -> None:
    def fetch(day: date) -> FetchResult:
        return FetchResult(FetchStatus.OK, participant_rows(150_000 if day == TODAY else 100_000))

    rt = Runtime(
        Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: at(19, 0)
    )
    rt.start(at(19, 0))
    rt.step(at(19, 0))
    view = rt.state()["snapshot"]["participant"]
    assert view is not None and view["as_of"] == TODAY.isoformat()
    rt2 = Runtime(
        Fake(), cfg(tmp_path), contracts=CONTRACTS, participant=fetch, wall=lambda: at(20, 30)
    )
    rt2.start(at(20, 30))
    rt2.step(at(20, 30))
    assert rt2.state()["snapshot"]["participant"] == view


def test_a_monitor_running_at_0920_waits_for_a_clean_mid(tmp_path: Path) -> None:
    class Wide(Fake):
        wide = True

        def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain:
            ch = super().option_chain(scrip, seg, expiry)
            if not self.wide:
                return ch
            return replace(
                ch,
                strikes={
                    k: {n: replace(s, bid=s.bid * 0.6, ask=s.ask * 1.4) for n, s in v.items()}
                    for k, v in ch.strikes.items()
                },
            )

    fake = Wide()
    wall = [at(9, 10)]
    rt = make(tmp_path, fake, at(9, 10), wall)
    for m in range(20, 27):  # spreads too wide from 09:20 to past 09:25
        wall[0] = at(9, m)
        feed_prices(rt)
        rt.step(at(9, m))
    assert rt.state()["snapshot"]["straddle_ref"] is None
    fake.wide = False
    wall[0] = at(9, 27)
    feed_prices(rt)
    rt.step(at(9, 27))
    assert rt.state()["snapshot"]["straddle_ref"]["basis"] == "mid"
