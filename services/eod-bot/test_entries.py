import datetime as dt
from typing import Any

import core
import entries
import pandas as pd
import pytest

Candle = tuple[float, float, float, float, float]


def day_bars(
    date: dt.date | str, first: Candle, rest_close: float = 100.0, n: int = 5
) -> list[dict[str, Any]]:
    """One session of 5-min bars: `first` = (open, high, low, close, volume), then n flat
    bars."""
    t0 = pd.Timestamp(f"{date} 09:15")
    o, h, lo, c, v = first
    rows: list[dict[str, Any]] = [
        {"date": t0, "open": o, "high": h, "low": lo, "close": c, "volume": v}
    ]
    rows += [
        {
            "date": t0 + pd.Timedelta(minutes=5 * (i + 1)),
            "open": rest_close,
            "high": rest_close + 0.5,
            "low": rest_close - 0.5,
            "close": rest_close,
            "volume": 500,
        }
        for i in range(n)
    ]
    return rows


def session(today_first: Candle, prior_first_vol: float = 1000) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for d in pd.bdate_range("2026-11-16", periods=10):  # 10 prior sessions closing at 100
        rows += day_bars(d.date(), (100, 100.5, 99.5, 100, prior_first_vol))
    rows += day_bars("2026-11-30", today_first, rest_close=today_first[3])
    return pd.DataFrame(rows)


STRONG = (
    101.0,
    103.0,
    100.8,
    102.6,
    3000,
)  # +1% gap, green, closes above prev close, 3x volume


def test_strong_start_levels():
    s = entries.strong_start(session(STRONG))
    assert s["ok"], s["reason"]
    assert s["gap"] == pytest.approx(0.01) and s["rvol"] == pytest.approx(3.0)
    assert s["entry"] == 103.05 and s["stop"] == 100.8


@pytest.mark.parametrize(
    "first,reason",
    [
        ((99.5, 101, 99.0, 100.8, 3000), "gap"),  # gap down
        ((105.0, 107, 104.5, 106.5, 3000), "gap"),  # 5% gap: EP territory, not "minor"
        ((101.0, 103, 100.8, 100.9, 3000), "not green"),  # red first candle
        ((101.0, 103, 100.8, 102.6, 1200), "rvol"),  # no volume
        ((101.0, 109, 100.8, 102.6, 3000), "stop"),  # range too wide for a small stop
    ],
)
def test_weak_starts_rejected(first: Candle, reason: str):
    s = entries.strong_start(session(first))
    assert not s["ok"] and reason in s["reason"]


def test_red_candle_closing_below_prev_close_flagged():
    s = entries.strong_start(session((100.5, 101, 99.0, 99.6, 3000)))
    assert "below previous close" in s["reason"]


def test_needs_prior_day():
    df = pd.DataFrame(day_bars("2026-11-30", STRONG))
    assert entries.strong_start(df)["ok"] is False


def test_retarget_keeps_r_multiple():
    assert entries.retarget(103.05, 100.8, 100, 95, 115) == pytest.approx(
        103.05 + 3 * 2.25, abs=0.05
    )


def test_new_indicators():
    rows = [
        {"open": 100, "high": 101, "low": 99, "close": 100 + i * 0.1, "volume": 1000}
        for i in range(80)
    ]
    rows[-1].update({"open": 112, "high": 113, "low": 111, "close": 112.5, "volume": 4000})
    d = core.add_indicators(pd.DataFrame(rows)).iloc[-1]
    assert d["gap"] == pytest.approx(112 / (100 + 78 * 0.1) - 1)
    assert d["rvol"] == pytest.approx(4.0)
    assert d["ti65"] > 1
    assert d["range_5"] == pytest.approx(113 / 99 - 1)


def test_stop_capped_by_daily_range():
    bars = session(STRONG)  # opening-range stop 2.18%
    assert entries.strong_start(bars, adr=0.05)["ok"]  # cap 2.5%
    s = entries.strong_start(bars, adr=0.04)  # cap 2.0%
    assert not s["ok"] and "stop" in s["reason"]


def test_daily_range_uses_prior_days_only():
    assert entries.daily_range(session(STRONG)) == pytest.approx(100.5 / 99.5 - 1)


def test_hard_cap_3pct_without_adr():
    s = entries.strong_start(session((101.0, 104.0, 100.0, 103.5, 3000)))  # 3.9% stop
    assert not s["ok"] and "stop" in s["reason"]
