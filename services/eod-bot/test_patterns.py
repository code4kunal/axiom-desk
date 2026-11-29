from typing import Any

import core
import numpy as np
import pandas as pd
import patterns
import pytest


def bar(c: float, rng: float, vol: float, o: float | None = None) -> dict[str, float]:
    return {
        "open": c if o is None else o,
        "high": c + rng,
        "low": c - rng,
        "close": c,
        "volume": vol,
    }


def build(
    base_n: int = 140,
    bo_vol: float = 3000,
    flag_wide: tuple[float, ...] = (132, 128, 130, 127, 129, 126),
    flag_tight: tuple[float, ...] = (128, 128.5, 128, 128.4, 128.2, 128.3),
    wide_rng: float = 2.5,
    tight_rng: float = 0.6,
    wide_vol: float = 900,
    tight_vol: float = 400,
) -> pd.DataFrame:
    """Base ~93-106 for base_n bars -> breakout 110 on bo_vol -> 12-bar move to 136 -> flag."""
    rows = [bar(100 + (i % 10 - 5) * 1.0, 1.5, 1000) for i in range(base_n)]
    rows.append({"open": 105, "high": 111, "low": 104, "close": 110, "volume": bo_vol})
    rows += [bar(112 + 2 * i, 1.5, 2000) for i in range(13)]  # peak bar high = 137.5
    rows += [bar(c, wide_rng, wide_vol) for c in flag_wide]
    rows += [bar(c, tight_rng, tight_vol) for c in flag_tight]
    return pd.DataFrame(rows)


def test_textbook_flag_detected():
    m = patterns.tight_flag(build())
    assert m["flag_ok"] is True
    assert m["breakout_vol_x"] == pytest.approx(3.0)
    assert m["move_pct"] == pytest.approx(137.5 / 105.5 - 1)
    assert m["flag_len"] == 12
    assert m["flag_above_pivot"] and m["flag_above_poc"] and m["contracting"]
    assert m["flag_pivot"] == pytest.approx(129.1) and m["flag_stop"] == pytest.approx(127.4)
    assert m["sl_pct"] < 0.02


@pytest.mark.parametrize(
    "kwargs,why",
    [
        ({"bo_vol": 1100}, "breakout without volume"),
        (
            {
                "flag_wide": (120, 112, 108, 104, 106, 103),
                "flag_tight": (104, 104.5, 104, 104.4, 104.2, 104.3),
            },
            "flag too deep",
        ),
        ({"wide_vol": 2500, "tight_vol": 2500}, "no volume dry-up"),
        (
            {"flag_wide": (128,) * 6, "wide_rng": 1.0, "tight_rng": 2.0},
            "range expanding, not tightening",
        ),
    ],
)
def test_flag_rejected(kwargs: dict[str, Any], why: str):
    assert patterns.tight_flag(build(**kwargs))["flag_ok"] is False, why


def test_short_base_returns_empty():
    m = patterns.tight_flag(build(base_n=60))
    assert m["flag_ok"] is False and set(m) == set(patterns.FLAG_KEYS)


def test_flag_still_forming_is_not_ok():
    df = build().iloc[:-9]  # only 3 bars after the peak
    assert patterns.tight_flag(df)["flag_ok"] is False


def test_volume_profile_poc_at_heaviest_price():
    df = pd.DataFrame([bar(100, 1, 100), bar(110, 1, 5000), bar(120, 1, 100)])
    poc, va_lo, va_hi = patterns.volume_profile(df)
    assert 108 < poc < 112 and va_lo <= poc <= va_hi


def test_screen_one_uses_flag_levels():
    sc = {
        "name": "tf",
        "side": "long",
        "when": "flag_ok and flag_above_poc and sl_pct <= 0.06",
        "entry": "flag_pivot * 1.001",
        "stop": "flag_stop",
        "target": "entry + 3 * (entry - stop)",
    }
    s = core.screen_one(build(), sc)
    assert s is not None
    assert (
        s["entry"] == 129.25
        and s["stop"] == 127.4
        and s["target"] == pytest.approx(134.8, abs=0.05)
    )


def test_flag_volume_ratio_condition_isolated():
    df = build()
    m = patterns.tight_flag(df)
    assert m["flag_ok"] and 0.2 < m["flag_vol_ratio"] < 0.7 and m["dryup_vol_ratio"] < 1
    assert patterns.tight_flag(df, dryup_max=0.2)["flag_ok"] is False  # only this threshold changed


def bottoming(
    fall: bool = True, thrust_vol: int = 5000, flag_low: float = 132.0, n_flag: int = 12
) -> pd.DataFrame:
    """~200 sessions falling 200 -> 100, 6-session thrust to 140, then a tight flag."""
    closes: list[float] = list(np.linspace(200, 100, 200)) if fall else [100.0] * 200
    vols = [1000] * 200
    closes += [105, 112, 120, 128, 135, 140]
    vols += [thrust_vol] * 6
    closes += [136.0] * n_flag
    vols += [300] * n_flag
    df = pd.DataFrame({"close": closes, "volume": vols})
    df["open"] = df["close"]
    df["high"] = df["close"] * 1.01
    df["low"] = df["close"] * 0.99
    df.loc[206:, "low"] = flag_low  # flag lows
    df.loc[205, "high"] = 141.0  # thrust peak
    return df


def test_bottom_flag_detected():
    m = patterns.bottom_flag(bottoming())
    assert m["bottom_ok"], m
    assert m["thrust_pct"] >= 0.30 and m["fall_pct"] >= 0.30 and m["flag_len"] == 12


@pytest.mark.parametrize(
    "kw",
    [{"fall": False}, {"thrust_vol": 1500}, {"flag_low": 105.0}, {"n_flag": 1}],
    ids=["no-prior-fall", "no-volume", "deep-flag", "no-flag-yet"],
)
def test_bottom_flag_rejects(kw: dict[str, Any]):
    assert not patterns.bottom_flag(bottoming(**kw))["bottom_ok"]


def test_namespace_uses_screener_pattern():
    ns = core.namespace(bottoming(), {"pattern": "bottom_flag"})
    assert ns["bottom_ok"] and "flag_ok" not in ns


@pytest.mark.parametrize(
    "param",
    [
        {"give_back_max": 0.05},
        {"dryup_max": 0.01},
        {"tight_max": 0.001},
        {"flag_min": 20},
        {"flag_max_depth": 0.01},
    ],
)
def test_each_bottom_threshold_is_enforced(param: patterns.BottomParams):
    """Textbook case passes at defaults; tightening any one threshold alone must reject it."""
    assert patterns.bottom_flag(bottoming())["bottom_ok"]
    assert not patterns.bottom_flag(bottoming(), **param)["bottom_ok"]


def leader(n_up: int = 160, flag: int = 8) -> pd.DataFrame:
    """Long steady uptrend (no fresh base breakout near the peak), then a tight low-volume flag."""
    up = [100 * 1.004**i for i in range(n_up)]
    fl = [up[-1] * (0.96 + (0.03 if i % 2 else 0) * (1 - i / flag)) for i in range(flag)]  # narrows
    c = np.array(up + fl)
    v = np.array([1000.0] * n_up + [400.0] * flag)
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": v})


def test_continuation_flag_found_where_base_breakout_flag_is_not():
    df = leader()
    assert not patterns.tight_flag(df)["flag_ok"]  # breakout from the 6-month base is long gone
    m = patterns.tight_flag(df, continuation=True)
    assert m["flag_ok"] and m["move_pct"] >= 0.20 and m["flag_pivot"] > m["flag_stop"]
