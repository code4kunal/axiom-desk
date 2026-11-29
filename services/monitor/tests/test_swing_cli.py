import json
import math
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from axiom_data.vendors.dhan import Chain, DhanClient, parse_chain
from axiom_monitor import swing
from axiom_monitor.swing import (
    DEFAULT_CONFIG,
    SnapshotSource,
    Und,
    clean_quotes,
    load_config,
    market_open,
    render,
    scan,
    to_payload,
    watch_pass,
)
from axiom_monitor.tick import IST

SNAP = Path(swing.__file__).resolve().parents[2] / "snapshots" / "swing-synthetic.json"


@pytest.fixture
def src() -> SnapshotSource:
    return SnapshotSource(SNAP)


def test_scan_covers_every_configured_underlying(src: SnapshotSource) -> None:
    cfg = load_config(DEFAULT_CONFIG)
    rep = scan(src, cfg, src.as_of)
    assert rep["notes"] == []
    assert set(rep["markets"]) == {u.name for u in cfg.underlyings}
    ideas = rep["ideas"]
    assert ideas and [i.score for i in ideas] == sorted((i.score for i in ideas), reverse=True)
    for i in ideas:
        pr = i.profile
        assert pr.max_loss is not None and pr.max_loss > 0 and pr.max_profit is not None
        assert 0 < pr.pop < 1 and i.score > 0 and i.ev_rv > 0
        assert 14 <= i.dte <= 60
        lot = next(u.lot for u in cfg.underlyings if u.name == i.underlying)
        assert all(abs(leg.qty) == lot for leg in i.legs)
    text = render(rep, 5)
    assert "SYNTHETIC SNAPSHOT" in text and "not investment advice" in text


def test_regime_routes_structures(src: SnapshotSource) -> None:
    rep = scan(src, load_config(DEFAULT_CONFIG), src.as_of)
    for i in rep["ideas"]:
        assert i.kind in rep["markets"][i.underlying]["regime"]


def test_payload_round_trips_through_parse_chain(src: SnapshotSource) -> None:
    u = Und("NIFTY", 13, "IDX_I", "INDEX", 75, True)
    c = src.chain(u, date(2026, 12, 15))
    assert parse_chain(to_payload(c)) == c


class Scaled(SnapshotSource):
    """Snapshot with every put quote multiplied: a sharp sell-off in put prices."""

    def __init__(self, path: Path, k: float) -> None:
        super().__init__(path)
        self.k = k

    def chain(self, u: Und, expiry: date) -> Chain:
        c = super().chain(u, expiry)
        strikes = {
            s: {
                n: replace(x, bid=x.bid * self.k, ask=x.ask * self.k, ltp=x.ltp * self.k)
                if n == "PE"
                else x
                for n, x in sides.items()
            }
            for s, sides in c.strikes.items()
        }
        return Chain(c.spot, strikes)


def test_watch_alerts_once_and_fires_exits(src: SnapshotSource) -> None:
    cfg = load_config(DEFAULT_CONFIG)
    state: dict[str, Any] = {}
    alerts: list[str] = []
    rep = watch_pass(src, cfg, src.as_of, state, alerts.append)
    setups = [a for a in alerts if a.startswith("SETUP")]
    want = sum(i.score >= cfg.alert_min_score for i in rep["ideas"])
    assert want > 0 and len(setups) == want
    watch_pass(src, cfg, src.as_of, state, alerts.append)
    assert len([a for a in alerts if a.startswith("SETUP")]) == want  # no repeats the same day

    # paper-track the best credit spread whose put side is short
    last: list[dict[str, Any]] = state["last_scan"]
    pick = next(d for d in last if d["name"] in ("bull put spread", "iron condor"))
    state["paper"] = {"P1": pick}
    alerts.clear()
    watch_pass(src, cfg, src.as_of, state, alerts.append)
    assert not [a for a in alerts if a.startswith("EXIT")]  # unchanged mids: no exit
    assert state["paper"]["P1"]["last"]["pnl"] == pytest.approx(0.0, abs=1e-6)

    crash = Scaled(SNAP, 4.0)
    watch_pass(crash, cfg, crash.as_of, state, alerts.append)
    exits = [a for a in alerts if a.startswith("EXIT")]
    assert len(exits) == 1 and "stop loss" in exits[0]
    assert "adjust" not in exits[0]  # premiums moved, spot did not: deltas unchanged
    watch_pass(crash, cfg, crash.as_of, state, alerts.append)
    assert len([a for a in alerts if a.startswith("EXIT")]) == 1  # fired once

    expiry = min(date.fromisoformat(x["expiry"]) for x in pick["legs"])
    late = datetime(expiry.year, expiry.month, expiry.day, 10, 0, tzinfo=IST) - timedelta(days=5)
    watch_pass(src, cfg, late, state, alerts.append)
    assert "time exit" in [a for a in alerts if a.startswith("EXIT")][-1]


def test_clean_quotes_drop_untraded_wide_and_one_sided(src: SnapshotSource) -> None:
    c = src.chain(Und("NIFTY", 13, "IDX_I", "INDEX", 75, True), date(2026, 12, 15))
    k = sorted(c.strikes)[len(c.strikes) // 2]
    ce, pe = c.strikes[k]["CE"], c.strikes[k]["PE"]
    bad = Chain(
        c.spot,
        {
            k: {"CE": replace(ce, volume=0.0), "PE": pe},
            k + 1: {"CE": replace(ce, ask=ce.bid * 2), "PE": replace(pe, bid=0.0)},
        },
    )
    assert set(clean_quotes(bad, 0.2)) == {(k, False)}


def test_market_hours() -> None:
    assert market_open(datetime(2026, 11, 27, 10, 0, tzinfo=IST))
    assert not market_open(datetime(2026, 11, 28, 10, 0, tzinfo=IST))  # Saturday
    assert not market_open(datetime(2026, 12, 25, 10, 0, tzinfo=IST))  # holiday
    assert not market_open(datetime(2026, 11, 27, 15, 31, tzinfo=IST))
    assert not market_open(datetime(2026, 11, 27, 9, 14, tzinfo=IST))


def test_telegram_skips_without_env_and_never_leaks_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    swing.telegram("hi", {})  # no env: no network call, no output
    assert capsys.readouterr().err == ""
    monkeypatch.setattr(swing, "TELEGRAM_API", "http://127.0.0.1:9/bot{token}/sendMessage")
    swing.telegram("hi", {"TELEGRAM_BOT_TOKEN": "SECRET123", "TELEGRAM_CHAT_ID": "1"})
    err = capsys.readouterr().err
    assert "telegram send failed" in err and "SECRET123" not in err
    # a pasted token with whitespace makes http.client reject the URL, echoing it (and the token)
    swing.telegram("hi", {"TELEGRAM_BOT_TOKEN": "SEC RET123", "TELEGRAM_CHAT_ID": "1"})
    err = capsys.readouterr().err
    assert "telegram send failed" in err and "RET123" not in err


def test_cli_scan_track_watch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    st = tmp_path / "s.json"
    swing.main(["--state", str(st), "scan", "--snapshot", str(SNAP), "--top", "2"])
    assert "#1 " in capsys.readouterr().out
    swing.main(["--state", str(st), "track", "1"])
    assert "no order sent" in capsys.readouterr().out
    swing.main(["--state", str(st), "watch", "--snapshot", str(SNAP), "--once"])
    out = capsys.readouterr().out
    assert "pass ok" in out and "ALERT SETUP" in out
    saved = json.loads(st.read_text())
    (pos,) = saved["paper"].values()
    assert math.isclose(pos["last"]["pnl"], 0.0, abs_tol=1e-6)
    with pytest.raises(SystemExit):
        swing.main(["--state", str(st), "track", "99"])


def test_watch_survives_dhan_http_errors_through_the_real_transport(
    tmp_path: Path, src: SnapshotSource
) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from axiom_data.vendors import dhan

    class TooMany(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b'{"errorCode":"DH-904"}')

        do_GET = do_POST = _reply

        def log_message(self, format: str, *args: Any) -> None:
            return None

    srv = HTTPServer(("127.0.0.1", 0), TooMany)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    local = f"http://127.0.0.1:{srv.server_port}"

    def to_local(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Any:
        return dhan.urllib_transport(method, url.replace(dhan.BASE, local), headers, body)

    cfg = load_config(DEFAULT_CONFIG)
    state: dict[str, Any] = {}
    watch_pass(src, cfg, src.as_of, state, lambda _m: None)
    state["paper"] = {"P1": state["last_scan"][0]}
    live = swing.LiveSource(
        DhanClient("cid", "tok", transport=to_local), tmp_path / "iv.json", src.as_of.date()
    )
    alerts: list[str] = []
    try:
        rep = watch_pass(live, cfg, src.as_of, state, alerts.append)
    finally:
        srv.shutdown()
    assert rep["ideas"] == [] and any("429" in n for n in rep["notes"])
    assert any(a.startswith("PAPER P1: cannot mark") for a in alerts)


def test_watch_keeps_positions_tracked_while_a_pass_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    st = tmp_path / "s.json"
    swing.main(["--state", str(st), "scan", "--snapshot", str(SNAP)])
    swing.main(["--state", str(st), "track", "1"])
    real = swing.watch_pass

    def track_mid_pass(*a: Any) -> dict[str, Any]:
        rep = real(*a)
        disk = json.loads(st.read_text())  # another shell: untrack the old one, track a new one
        disk["paper"] = {"P9-x": disk["last_scan"][1]}
        st.write_text(json.dumps(disk))
        return rep

    monkeypatch.setattr(swing, "watch_pass", track_mid_pass)
    swing.main(["--state", str(st), "watch", "--snapshot", str(SNAP), "--once"])
    assert list(json.loads(st.read_text())["paper"]) == ["P9-x"]
    assert not list(tmp_path.glob("*.tmp"))
