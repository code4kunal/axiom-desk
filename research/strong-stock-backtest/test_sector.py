"""Sector rotation checks (pure logic, no network)."""

import numpy as np
import pandas as pd
import pytest
from sector import (
    breadth,
    lowvol_weights,
    mix,
    sector_score,
    sector_targets,
    trend_ok,
    trend_weights,
)


def _idx(n=300):
    t = np.arange(n)
    return pd.DataFrame(
        {"up": 100 * 1.002**t, "flat": 100 + 0 * t, "down": 100 * 0.999**t, "mid": 100 * 1.001**t},
        index=pd.bdate_range("2020-01-01", periods=n),
    )


def test_sector_score_is_causal_and_ranks_strongest_first():
    idx = _idx()
    s = sector_score(idx)
    assert s.iloc[-1].idxmax() == "up" and s.iloc[-1].idxmin() == "down"
    bumped = idx.copy()
    bumped.iloc[-1] *= [0.5, 3.0, 1.0, 1.0]  # last day only
    pd.testing.assert_frame_equal(sector_score(bumped).iloc[:-1], s.iloc[:-1])
    assert s.iloc[:251].isna().all().all()  # needs a full 252-day lookback


def test_trend_ok_needs_close_above_sma50_above_sma200():
    t = trend_ok(_idx()).iloc[-1]
    assert t["up"] and not t["down"] and not t["flat"]
    # bounce off a long fall: close above SMA50, SMA50 still under SMA200
    v = np.r_[100 * 0.998 ** np.arange(260), 100 * 0.998**259 * 1.003 ** np.arange(1, 41)]
    v = pd.DataFrame({"v": v})
    assert v["v"].iloc[-1] > v["v"].rolling(50).mean().iloc[-1]
    assert not trend_ok(v).iloc[-1]["v"]


def test_failed_trend_and_empty_slots_go_to_safe_pool():
    score = pd.Series({"a": 3.0, "b": 2.0, "c": 1.0, "d": 0.0})
    trend = pd.Series({"a": True, "b": False, "c": True, "d": True})
    every = pd.Series(True, score.index)
    mom6 = pd.Series({"gilt": 0.03, "gold": -0.02, "liquid": 0.03})
    w = sector_targets(score, trend, every, mom6)
    assert w == pytest.approx({"sec_a": 1 / 3, "sec_c": 1 / 3, "gilt": 1 / 6, "liquid": 1 / 6})
    assert sector_targets(score, trend, every, mom6, gate=False) == pytest.approx(
        {"sec_a": 1 / 3, "sec_b": 1 / 3, "sec_c": 1 / 3}
    )
    only_d = pd.Series({"a": False, "b": False, "c": False, "d": True})
    w = sector_targets(score, trend, only_d, mom6)
    assert w == pytest.approx({"sec_d": 1 / 3, "gilt": 1 / 3, "liquid": 1 / 3})
    assert sum(w.values()) == pytest.approx(1)


def test_mix_scales_and_adds_overlaps():
    w = mix([(0.7, {"x": 0.5, "gold": 0.5}), (0.3, {"sec_a": 0.5, "gold": 0.5})])
    assert w == pytest.approx({"x": 0.35, "gold": 0.5, "sec_a": 0.15})


def test_breadth_counts_only_eligible_names_with_an_sma():
    t = np.arange(260)
    c = pd.DataFrame({"up": 100 + t, "down": 400 - t, "young": np.r_[[np.nan] * 200, 50 + t[:60]],
                      "out": 100 + t})  # fmt: skip
    elig = pd.DataFrame(True, c.index, c.columns)
    elig["out"] = False
    b = breadth(c, elig)
    assert b.iloc[-1] == pytest.approx(0.5)  # up yes, down no; young has no SMA; out ineligible
    assert np.isnan(b.iloc[198])


def test_lowvol_picks_calmest_names_weighted_by_inverse_vol():
    vol = pd.Series({"a": 0.1, "b": 0.2, "c": 0.4, "d": np.nan, "e": 0.0})
    w = lowvol_weights(vol, n=2)
    assert w == pytest.approx({"a": 2 / 3, "b": 1 / 3})  # d has no history, e is a frozen quote


def test_trend_sleeve_sends_failed_slots_to_liquid():
    px = pd.Series({"x": 11.0, "y": 9.0, "z": 10.0})
    sma = pd.Series({"x": 10.0, "y": 10.0, "z": 10.0})
    assert trend_weights(px, sma, ("x", "y", "z")) == pytest.approx({"x": 1 / 3, "liquid": 2 / 3})
    assert trend_weights(px, sma, ("x",)) == {"x": 1.0}
