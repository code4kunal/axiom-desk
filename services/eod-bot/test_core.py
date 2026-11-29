import math
from pathlib import Path

import core
import pandas as pd
import pytest
import store
import yaml

BREAKOUT = {
    "name": "bo",
    "side": "long",
    "when": "close > hh_20 and volume > 2 * avg_vol_20",
    "entry": "high * 1.001",
    "stop": "low",
    "target": "entry + 2 * (entry - stop)",
}


def candles(
    n: int = 60,
    last_high: float | None = None,
    last_close: float | None = None,
    last_vol: int = 1000,
) -> pd.DataFrame:
    """Flat series at 100 with high 101 / low 99, last bar optionally a breakout."""
    rows: list[dict[str, float | None]] = [
        {"open": 100, "high": 101, "low": 99, "close": 100, "volume": 1000} for _ in range(n)
    ]
    if last_high is not None:
        rows[-1] = {
            "open": 100,
            "high": last_high,
            "low": 99.5,
            "close": last_close,
            "volume": last_vol,
        }
    return pd.DataFrame(rows)


def test_hh_20_excludes_today():
    d = core.add_indicators(candles(last_high=110, last_close=109))
    assert d["hh_20"].iloc[-1] == 101  # today's 110 must not be in its own breakout level


def test_breakout_matches_and_levels():
    s = core.screen_one(candles(last_high=110, last_close=109, last_vol=5000), BREAKOUT)
    assert s == {
        "screener": "bo",
        "side": "long",
        "entry": 110.1,
        "stop": 99.5,
        "target": 131.3,
    }


def test_no_match_without_volume():
    assert core.screen_one(candles(last_high=110, last_close=109, last_vol=1500), BREAKOUT) is None


def test_short_history_never_matches():
    sc = {**BREAKOUT, "when": "close > sma_200"}
    assert core.screen_one(candles(n=60, last_high=110, last_close=109), sc) is None


def test_inconsistent_levels_rejected():
    sc = {**BREAKOUT, "stop": "high * 2"}  # stop above entry for a long
    assert core.screen_one(candles(last_high=110, last_close=109, last_vol=5000), sc) is None


def test_tick_rounding():
    s = core.screen_one(
        candles(last_high=110.03, last_close=109, last_vol=5000), BREAKOUT, tick=0.05
    )
    assert s is not None
    assert math.isclose(s["entry"] / 0.05, round(s["entry"] / 0.05))


def test_unknown_name_is_clear_error():
    with pytest.raises(ValueError, match="unknown name"):
        core.screen_one(candles(), {**BREAKOUT, "when": "close > vwap"})


def test_no_builtins_in_rules():
    with pytest.raises(NameError):
        core.evaluate("__import__('os')", {})


def test_shipped_config_parses_and_runs():
    cfg = yaml.safe_load(Path(__file__).with_name("config.yaml").read_text())
    # every expression of every screener must resolve its names
    for sc in cfg["screeners"] + cfg.get("forex", {}).get("screeners", []):
        ns = core.namespace(candles(n=250), sc) | {"entry": 1.0, "stop": 1.0}
        for key in ("when", "entry", "stop", "target"):
            core.evaluate(sc[key], ns)


@pytest.mark.parametrize(
    "status,side,ltp,expected",
    [
        ("pending", "long", 109.9, ("pending", None)),
        ("pending", "long", 110.0, ("triggered", "ENTRY")),
        (
            "pending",
            "long",
            95.0,
            ("pending", None),
        ),  # below stop before entry: not an event
        ("triggered", "long", 120.0, ("target", "TARGET")),
        ("triggered", "long", 100.0, ("stopped", "STOP")),
        ("triggered", "long", 110.0, ("triggered", None)),
        ("target", "long", 90.0, ("target", None)),
        ("stopped", "long", 130.0, ("stopped", None)),
        ("pending", "short", 110.0, ("triggered", "ENTRY")),
        ("pending", "short", 110.1, ("pending", None)),
        ("triggered", "short", 100.0, ("target", "TARGET")),
        ("triggered", "short", 120.0, ("stopped", "STOP")),
    ],
)
def test_step(status: str, side: str, ltp: float, expected: tuple[str, str | None]):
    if side == "long":
        assert core.step(status, side, 110, 100, 120, ltp) == expected
    else:
        assert core.step(status, side, 110, 120, 100, ltp) == expected


def test_store_latest_batch_and_dedupe(tmp_path: Path):
    con = store.connect(tmp_path / "w.db")
    store.add(con, "2026-11-27", "INFY", 1, "bo", "long", 10, 9, 12)
    store.add(con, "2026-11-30", "TCS", 2, "bo", "long", 10, 9, 12)
    store.add(con, "2026-11-30", "TCS", 2, "bo", "long", 11, 9, 13)  # re-run replaces, no duplicate
    assert [r["symbol"] for r in store.latest_batch(con, "2026-11-28")] == [
        "INFY"
    ]  # holiday rolls over
    batch = store.latest_batch(con, "2026-11-30")
    assert [(r["symbol"], r["entry"]) for r in batch] == [("TCS", 11)]
    store.set_status(con, batch[0]["id"], "stopped")
    assert store.active(con, "2026-11-30") == []


def test_round_tick_rejects_non_finite_tick_with_a_clear_error() -> None:
    assert core.round_tick(101.03, 0.05) == 101.05
    for bad in (float("nan"), float("inf")):
        with pytest.raises(TypeError, match="tick must be finite"):
            core.round_tick(100.0, bad)
