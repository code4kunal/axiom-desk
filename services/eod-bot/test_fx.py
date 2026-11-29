import math
from pathlib import Path
from typing import Any

import core
import fx_io
import pytest
import store


def series(n: int = 60, last: dict[str, str] | None = None) -> dict[str, Any]:
    """Twelve Data-shaped payload, newest first, string prices, no volume (as for forex)."""
    vals = [
        {
            "datetime": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}",
            "open": "1.10000",
            "high": "1.10100",
            "low": "1.09900",
            "close": "1.10000",
        }
        for i in range(n)
    ]
    if last:
        vals[-1].update(last)
    return {
        "meta": {"symbol": "EUR/USD"},
        "values": list(reversed(vals)),
        "status": "ok",
    }


def test_parse_series_orders_oldest_first_and_floats() -> None:
    df = fx_io.parse_series(series(last={"close": "1.12000"}))
    assert df["datetime"].is_monotonic_increasing
    assert df["close"].iloc[-1] == 1.12
    assert math.isnan(df["volume"].iloc[-1])


def test_parse_series_raises_on_api_error() -> None:
    with pytest.raises(RuntimeError, match="429"):
        fx_io.parse_series({"code": 429, "message": "run out of credits", "status": "error"})


def test_fx_breakout_levels_keep_5_decimals() -> None:
    sc = {
        "name": "fx",
        "side": "long",
        "when": "close > hh_20",
        "entry": "high + 0.00012",
        "stop": "low",
        "target": "entry + 2 * (entry - stop)",
    }
    df = fx_io.parse_series(series(last={"high": "1.10523", "low": "1.10011", "close": "1.10500"}))
    s = core.screen_one(df, sc, tick=fx_io.tick_for("EUR/USD"))
    assert s == {
        "screener": "fx",
        "side": "long",
        "entry": 1.10535,
        "stop": 1.10011,
        "target": 1.11583,
    }


def test_volume_rule_never_matches_forex() -> None:
    sc = {
        "name": "v",
        "side": "long",
        "when": "close > hh_20 and volume > avg_vol_20",
        "entry": "high",
        "stop": "low",
        "target": "high * 2",
    }
    df = fx_io.parse_series(series(last={"high": "1.2", "close": "1.19"}))
    assert core.screen_one(df, sc, tick=0.00001) is None


@pytest.mark.parametrize("sym,tick", [("EUR/USD", 0.00001), ("USD/JPY", 0.001), ("XAU/USD", 0.01)])
def test_tick_for(sym: str, tick: float) -> None:
    assert fx_io.tick_for(sym) == tick


def test_markets_have_independent_batches(tmp_path: Path) -> None:
    con = store.connect(tmp_path / "w.db")
    store.add(con, "2026-11-27", "INFY", 1, "bo", "long", 10, 9, 12)  # NSE batch made Thu for Fri
    store.add(con, "2026-11-28", "EUR/USD", 0, "fx", "long", 1.1, 1.0, 1.3, market="FX")
    nse = store.active(con, "2026-11-28")
    fx = store.active(con, "2026-11-28", market="FX")
    assert [r["symbol"] for r in nse] == ["INFY"]  # newer FX batch must not hide the NSE one
    assert [r["symbol"] for r in fx] == ["EUR/USD"]


def test_advance_fires_once_per_level() -> None:
    rows: list[dict[str, Any]] = [
        {"status": "pending", "side": "long", "entry": 1.1, "stop": 1.0, "target": 1.3}
    ]
    assert [e for _, e in core.advance(rows, 1.1)] == ["ENTRY"]
    assert core.advance(rows, 1.15) == []  # no repeat while price stays above entry
    assert [e for _, e in core.advance(rows, 1.31)] == ["TARGET"]
    assert core.advance(rows, 0.9) == []  # terminal
