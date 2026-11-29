import json
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from axiom_data.vendors.dhan import Bar, Chain, DhanError, Leg, Side
from axiom_monitor.config import Config, Underlying, load
from axiom_monitor.runtime import Runtime
from axiom_monitor.server import main as server_main
from axiom_monitor.server import make_handler
from axiom_monitor.tick import IST, Monitor, quotes_from, years_to_expiry
from axiom_options.guards import Limits
from axiom_quant.greeks import black76_greeks
from axiom_quant.surface import ssvi_w

GOLDEN = Path(__file__).parents[3] / "specs" / "quant" / "golden" / "surface" / "ssvi_chains.json"
CASE: dict[str, Any] = json.loads(GOLDEN.read_text())["cases"][0]  # nifty_weekly
EXPIRY = date(2026, 11, 24)
NOW = datetime(
    2026, 11, 18, 15, 30, tzinfo=IST
)  # exactly 6 days to expiry close, as the golden chain
NIFTY = Underlying("NIFTY", 13, "IDX_I", "INDEX", 50.0, True)


def chain(thin: bool = False) -> Chain:
    strikes: dict[float, dict[str, Side]] = {}
    quotes = CASE["quotes"]
    if thin:
        keep = {23900.0, 24400.0}  # the legs' strikes plus one more: too few to fit a slice
        quotes = [
            q for q in quotes if q["strike"] in keep or abs(q["strike"] - CASE["forward"]) < 30
        ]
    for q in quotes:
        i = CASE["quotes"].index(q)  # ids stay stable when the chain is thinned
        sides: dict[str, Side] = {}
        for j, (name, mid) in enumerate((("CE", q["call_mid"]), ("PE", q["put_mid"]))):
            half = max(0.025, mid * 0.002)
            sides[name] = Side(
                1000 + 2 * i + j,
                mid - half,
                mid + half,
                mid,
                mid * 1.1,
                1000.0 + i,
                900.0,
                5000.0,
                13.0,
                0.0,
            )
        strikes[q["strike"]] = sides
    return Chain(spot=CASE["forward"] - 5, strikes=strikes)


def sid(strike: float, name: str) -> int:
    i = [q["strike"] for q in CASE["quotes"]].index(strike)
    return 1000 + 2 * i + (0 if name == "CE" else 1)


class Fake:
    def __init__(self, legs: list[Leg], thin: bool = False, fail: int | None = None) -> None:
        self.legs, self.thin, self.fail = legs, thin, fail

    def positions(self) -> list[Leg]:
        if self.fail:
            raise DhanError(self.fail, "/positions", "Invalid token")
        return self.legs

    def expiries(self, scrip: int, seg: str) -> list[date]:
        return [EXPIRY, EXPIRY + timedelta(days=7)]

    def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain:
        assert expiry == EXPIRY
        return chain(self.thin)

    def daily_closes(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[float]:
        return [24000 * (1.001 if i % 2 else 0.999) for i in range(30)]  # RV ~3%, below the ~13% IV

    def daily_bars(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        return []

    def intraday_5m(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[Bar]:
        return []


def strangle(pnl: float = -500.0) -> list[Leg]:
    return [
        Leg(
            sid(23900.0, "PE"),
            "NIFTY-Nov2026-23900-PE",
            "NSE_FNO",
            -75,
            "PE",
            23900.0,
            EXPIRY,
            0.0,
            pnl / 2,
        ),
        Leg(
            sid(24400.0, "CE"),
            "NIFTY-Nov2026-24400-CE",
            "NSE_FNO",
            -75,
            "CE",
            24400.0,
            EXPIRY,
            0.0,
            pnl / 2,
        ),
        Leg(35001, "NIFTY-Nov2026-FUT", "NSE_FNO", 25, None, None, EXPIRY, 0.0, 0.0),
        Leg(77, "RELIANCE-Nov2026-1400-CE", "NSE_FNO", 500, "CE", 1400.0, EXPIRY, 0.0, 0.0),
        Leg(78, "NIFTYNXT50-Nov2026-FUT", "NSE_FNO", 25, None, None, EXPIRY, 0.0, 0.0),  # not NIFTY
    ]


def config(**limits: float) -> Config:
    lim = {"max_loss": 25_000.0, "max_abs_delta": 150.0, "max_abs_gamma": 5.0} | limits
    return Config(
        0.065, (NIFTY,), Limits(lim["max_loss"], lim["max_abs_delta"], lim["max_abs_gamma"]), 0.2
    )


def test_years_to_expiry_matches_golden_horizon() -> None:
    assert years_to_expiry(EXPIRY, NOW) == pytest.approx(CASE["t"], rel=1e-12)


def test_tick_prices_the_book_off_the_surface() -> None:
    out = Monitor(Fake(strangle()), config()).tick(NOW)
    assert out["ok"] and out["errors"] == []
    (book,) = out["books"]
    # independent expectation: greeks at the generating SSVI vol
    exp_delta = 25.0
    for strike, name in ((23900.0, "PE"), (24400.0, "CE")):
        k = __import__("math").log(strike / CASE["forward"])
        vol = (ssvi_w(k, CASE["theta"], CASE["rho"], CASE["phi"]) / CASE["t"]) ** 0.5
        exp_delta += (
            -75 * black76_greeks(CASE["forward"], strike, CASE["t"], 0.065, vol, name == "CE").delta
        )
    assert book["delta"] == pytest.approx(exp_delta, abs=0.05)
    assert book["vega"] < 0 and book["theta"] > 0 and book["blind_legs"] == []
    assert {leg["source"] for leg in book["legs"]} == {"surface", "future"}
    assert out["vol"]["NIFTY"]["atm_iv"] == pytest.approx(
        (CASE["theta"] / CASE["t"]) ** 0.5, rel=1e-3
    )
    assert out["vol"]["NIFTY"]["vrp"] == pytest.approx(
        out["vol"]["NIFTY"]["atm_iv"] - out["vol"]["NIFTY"]["rv20"], abs=1e-3
    )
    assert out["unmatched_legs"] == ["RELIANCE-Nov2026-1400-CE", "NIFTYNXT50-Nov2026-FUT"]
    assert out["oi"] and all(m["near"] in {"spot", "yours", "both"} for m in out["oi"])


def test_alerts_fire_once_then_clear() -> None:
    fake = Fake(strangle(pnl=-30_000))
    mon = Monitor(fake, config(max_abs_delta=1.0))
    first = mon.tick(NOW)["alerts_new"]
    assert {(a["guard"], a["scope"]) for a in first} == {("max_loss", "ALL"), ("delta", "NIFTY")}
    assert all(a["kind"] == "opened" and a["text"].startswith("NOT BACKTESTED") for a in first)
    assert mon.tick(NOW)["alerts_new"] == []
    fake.legs = strangle(pnl=-100)
    cleared = mon.tick(NOW)["alerts_new"]
    assert ("cleared", "max_loss") in {(a["kind"], a["guard"]) for a in cleared}


def test_thin_chain_makes_the_guard_blind_not_silent() -> None:
    out = Monitor(Fake(strangle(), thin=True), config()).tick(NOW)
    (book,) = out["books"]
    assert len(book["blind_legs"]) == 2
    assert any(a["guard"] == "guard_blind" for a in out["alerts_new"])
    assert any("surface" in m for m in out["oi"])


def test_expired_token_is_reported() -> None:
    out = Monitor(Fake([], fail=401), config()).tick(NOW)
    assert out["ok"] is False and "token expired" in out["errors"][0]


def test_example_config_loads() -> None:
    cfg = load(Path(__file__).parents[1] / "monitor.example.json")
    assert cfg.underlyings[0].scrip == 13 and cfg.limits.max_loss == 25000
    assert cfg.state_file.name == "state.json" and "~" not in str(cfg.state_file)
    assert cfg.scrip_master is not None and cfg.pass_s == 5 and cfg.feed_stale_s == 30


@pytest.fixture
def server(tmp_path: Path) -> Any:
    cfg = replace(config(), state_file=tmp_path / "state.json", pass_s=0.02)
    rt = Runtime(Fake(strangle()), cfg, wall=lambda: NOW)
    rt.start(NOW)
    rt.step(NOW)
    stop = threading.Event()
    rt.start_loop(stop)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rt, "k3y"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    stop.set()


def get(url: str, key: str | None) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, headers={"X-Monitor-Key": key} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_requires_key_and_serves_tick(server: str) -> None:
    assert get(server + "/health", None)[0] == 401
    assert get(server + "/health", "wrong")[0] == 401
    assert get(server + "/health", "k3y") == (200, {"ok": True})
    status, body = get(server + "/tick?after=0", "k3y")
    assert status == 200 and "items" in body
    status, body = get(server + "/state", "k3y")
    assert status == 200 and "books" in body["snapshot"]
    assert get(server + "/nope", "k3y")[0] == 404


def test_server_refuses_to_start_without_a_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("MONITOR_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["axiom-monitor", "--config", str(tmp_path / "none.json")])
    with pytest.raises(SystemExit, match="MONITOR_KEY"):
        server_main()
    rt = Runtime(Fake([]), replace(config(), state_file=tmp_path / "state.json"), wall=lambda: NOW)
    with pytest.raises(ValueError, match="key"):
        make_handler(rt, "")


def test_keyless_or_wrong_key_tick_never_drains_the_outbox(tmp_path: Path) -> None:
    cfg = replace(config(max_abs_delta=1.0), state_file=tmp_path / "state.json", pass_s=0.02)
    rt = Runtime(Fake(strangle(pnl=-30_000)), cfg, wall=lambda: NOW)
    rt.start(NOW)
    rt.step(NOW)
    stop = threading.Event()
    rt.start_loop(stop)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rt, "k3y"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, before = get(url + "/tick", "k3y")
        assert status == 200 and before["items"]
        for key in (None, "wrong"):
            for path in ("/tick?after=99999999999999999", "/state", "/health"):
                status, body = get(url + path, key)
                assert status == 401 and body == {"error": "bad or missing X-Monitor-Key"}
        assert get(url + "/tick", "k3y")[1]["items"] == before["items"]
    finally:
        httpd.shutdown()
        stop.set()


def test_tick_rejects_a_non_ascii_digit_cursor(server: str) -> None:
    assert get(server + "/tick?after=%C2%B2", "k3y") == (
        400,
        {"error": "after must be a whole number"},
    )


# --- n8n Code nodes, run in node, with a Telegram that can fail ------------------------

WORKFLOW = Path(__file__).parents[1] / "n8n-workflow.json"
FLOW = """
const fs = require('fs');
const { code, steps } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const s = {};
const run = (name, items) => new Function('$input', '$getWorkflowStaticData', code[name])(
  { first: () => items[0], all: () => items }, () => s);
const delivered = [];
const states = [];
for (const st of steps) {
  let out = run(st.node, [{ json: st.payload }]);
  if (out.length && code.Join) out = run('Join', out);
  let ok = true;
  for (const [n, o] of out.entries()) {  // Telegram sends item by item, stops at a failure
    if (n === st.fail_at) { ok = false; break; }
    delivered.push(o.json.text);
  }
  if (ok && out.length) run('Ack', out);
  states.push(JSON.parse(JSON.stringify(s)));
}
console.log(JSON.stringify({ delivered, states }));
"""


def run_flow(tmp_path: Path, steps: list[dict[str, Any]]) -> dict[str, Any]:
    wf: dict[str, Any] = json.loads(WORKFLOW.read_text())
    code = {
        n["name"]: n["parameters"]["jsCode"] for n in wf["nodes"] if "jsCode" in n["parameters"]
    }
    case, script = tmp_path / "flow.json", tmp_path / "flow.js"
    case.write_text(json.dumps({"code": code, "steps": steps}))
    script.write_text(FLOW)
    node = shutil.which("node")
    assert node is not None, "node is needed to run the n8n Code nodes"
    done = subprocess.run(
        [node, str(script), str(case)], capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    return out


def tick_payload(*texts: str, errors: tuple[str, ...] = ()) -> dict[str, Any]:
    items = [{"seq": 100 + i, "text": t} for i, t in enumerate(texts)]
    return {"items": items, "last_seq": 100 + len(texts) - 1, "errors": list(errors)}


def test_n8n_failed_send_moves_no_state_and_a_good_send_never_repeats(tmp_path: Path) -> None:
    p = tick_payload("guard A", "guard B", "guard C", errors=("token expired",))
    down = {"error": {"message": "connect ECONNREFUSED"}}
    got = run_flow(
        tmp_path,
        [
            {"node": "Alerts", "payload": p, "fail_at": 0},  # the send fails outright
            {"node": "Alerts", "payload": p, "fail_at": 1},  # fails after one message, if any
            {"node": "Alerts", "payload": p},
            {"node": "Down", "payload": down, "fail_at": 0},
            {"node": "Down", "payload": down},
            {"node": "Down", "payload": down},
            {"node": "Alerts", "payload": p, "fail_at": 0},
            {"node": "Alerts", "payload": p},
        ],
    )
    states, sent = got["states"], "\n\n".join(got["delivered"])
    assert set(states[0]) <= {"pending"}  # a failed send commits nothing
    assert states[1]["cursor"] == 102 and states[1]["lastError"] == "token expired"
    for text in ("guard A", "guard B", "guard C", "MONITOR ERROR", "Monitor back up"):
        assert sent.count(text) == 1, text
    assert sent.count("MONITOR DOWN") == 1 and states[3].get("down") is not True
    assert states[4]["down"] is True and states[6]["down"] is True and states[7]["down"] is False


def test_n8n_one_run_stays_under_the_telegram_limit_and_sends_the_rest_next(
    tmp_path: Path,
) -> None:
    texts = [f"insight {i:02d} " + "x" * 600 for i in range(12)]
    p = tick_payload(*texts)
    got = run_flow(tmp_path, [{"node": "Alerts", "payload": p}] * 3)
    assert all(len(m) <= 4096 for m in got["delivered"])
    sent = "\n\n".join(got["delivered"])
    assert all(sent.count(t) == 1 for t in texts)
    assert got["states"][-1]["cursor"] == p["last_seq"]


def test_eod_summary_says_stale_when_the_loop_is_down(tmp_path: Path) -> None:
    cfg = replace(config(), state_file=tmp_path / "state.json", pass_s=0.02, loop_stale_s=60.0)
    rt = Runtime(Fake(strangle()), cfg, wall=lambda: NOW)
    rt.start(NOW)
    rt.step(NOW)
    stop = threading.Event()
    loop = rt.start_loop(stop)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rt, "k3y"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/state"
    try:
        status, live = get(url, "k3y")
        stop.set()
        loop.join(5)
        status_dead, dead = get(url, "k3y")
    finally:
        httpd.shutdown()
    assert status == status_dead == 200  # a screen still reads the last state
    assert live["loop"]["ok"] is True and dead["loop"]["ok"] is False
    assert dead["loop"]["alive"] is False and "pass_age_s" in dead["loop"]

    wf: dict[str, Any] = json.loads(WORKFLOW.read_text())
    (summary,) = [n["parameters"]["jsCode"] for n in wf["nodes"] if n["name"] == "Summary"]
    script = tmp_path / "summary.js"
    script.write_text(
        "const fs = require('fs');\n"
        "const [code, body] = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));\n"
        "const out = new Function('$input', code)({ first: () => ({ json: body }) });\n"
        "console.log(JSON.stringify(out[0].json.text));\n"
    )
    node = shutil.which("node")
    assert node is not None
    texts: list[str] = []
    for body in (live, dead):
        case = tmp_path / "case.json"
        case.write_text(json.dumps([summary, body]))
        done = subprocess.run([node, str(script), str(case)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        texts.append(json.loads(done.stdout))
    assert texts[0].startswith("End of day") and "STALE" not in texts[0]
    assert texts[1].startswith("STALE") and "compute loop stopped" in texts[1]


def test_quote_quality_marks_wide_and_untraded_strikes() -> None:
    def side(bid: float, ask: float, volume: float) -> Side:
        return Side(1, bid, ask, ask, ask, 0.0, 0.0, volume, 0.0, 0.0)

    c = Chain(
        100.0,
        {
            95.0: {"CE": side(6.0, 6.2, 10), "PE": side(1.0, 1.1, 10)},  # tight: clean
            100.0: {"CE": side(2.0, 3.0, 10), "PE": side(2.4, 2.5, 10)},  # CE spread 40%: low
            105.0: {"CE": side(0.5, 0.52, 0), "PE": side(5.0, 5.2, 10)},  # CE untraded: low
            110.0: {"CE": side(0.0, 0.1, 10)},  # no bid: no mid, no put side
        },
    )
    got = {q.strike: (q.low_quality, q.call_mid, q.put_mid) for q in quotes_from(c, 0.2)}
    assert got[95.0] == (False, pytest.approx(6.1), pytest.approx(1.05))
    assert got[100.0][0] and got[105.0][0]
    assert got[110.0] == (False, None, None)


def test_n8n_an_error_whose_age_grows_is_sent_once(tmp_path: Path) -> None:
    def stale(age: float) -> dict[str, Any]:
        text = f"futures: near-month price is {age} s old; basis and build-up are off"
        return tick_payload(errors=(text,)) | {"items": [], "last_seq": 0}

    got = run_flow(tmp_path, [{"node": "Alerts", "payload": stale(a)} for a in (31, 91, 151.5)])
    assert "\n\n".join(got["delivered"]).count("MONITOR ERROR") == 1
