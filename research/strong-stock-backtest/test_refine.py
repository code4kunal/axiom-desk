"""Pick and exit refinements (pure logic, no network)."""

import numpy as np
import pandas as pd
import pytest
from refine import buffer_pick, held_label, regime_label, strong_filter, vol_target


def test_buffer_keeps_held_names_inside_rank_band_and_refills():
    rank = pd.Series({"a": 1.0, "b": 2.0, "c": 3.0, "d": 4.0, "x": 5.0, "y": np.nan})
    assert buffer_pick(rank, ["x", "y"], n=3, keep=5) == ["x", "a", "b"]  # y ineligible, dropped
    assert buffer_pick(rank, ["x"], n=3, keep=4) == ["a", "b", "c"]  # x fell out of the band
    assert buffer_pick(rank, [], n=2, keep=4) == ["a", "b"]


def test_strong_filter_needs_trend_near_high_and_not_the_wildest():
    n = 300
    t = np.arange(n)
    rng = np.random.default_rng(0)
    c = pd.DataFrame({
        "steady": 100 * 1.001**t,
        "wild": 100 * 1.001**t * np.exp(rng.normal(0, 0.06, n)),
        "fallen": np.r_[100 * 1.003 ** t[:250], 100 * 1.003**249 * 0.99 ** np.arange(1, 51)],
        "calm2": 100 * 1.0012**t, "calm3": 100 * 1.0011**t, "calm4": 100 * 1.0013**t,
        # above SMA200 but 34% off a fresh high
        "crashed": np.r_[np.full(200, 100.0), 100 * 1.015 ** np.arange(1, 91),
                         100 * 1.015**90 * 0.965 ** np.arange(1, 11)],
        # within 15% of its high but under SMA200
        "sagging": np.r_[100 * 1.002 ** t[:200], 100 * 1.002**199 * 0.9985 ** np.arange(1, 101)],
    })  # fmt: skip
    base = pd.DataFrame(True, c.index, c.columns)
    last = strong_filter(c, base).iloc[-1]
    assert last["steady"] and last["calm2"]
    assert not last["fallen"]  # ~40% off its high and under SMA200
    no_vol_cut = strong_filter(c, base, vol_cut=1.0).iloc[-1]  # isolate the trend and high rules
    assert no_vol_cut["steady"] and not no_vol_cut["crashed"] and not no_vol_cut["sagging"]
    assert not last["wild"]  # top fifth of volatility among the eligible
    base["steady"] = False
    assert not strong_filter(c, base).iloc[-1]["steady"]


def test_vol_target_scales_down_hot_baskets_only():
    d = pd.bdate_range("2021-01-01", periods=80)
    hot = np.tile([0.03, -0.03], 40)  # ~48% annualised
    rets = pd.DataFrame({"a": hot, "b": hot, "c": np.full(80, 0.001)}, index=d)
    w = vol_target({"a": 0.5, "b": 0.5}, rets, 0.12)
    k = 0.12 / (pd.Series(hot[-60:]).std() * 252**0.5)
    assert w == pytest.approx({"a": 0.5 * k, "b": 0.5 * k, "liquid": 1 - k})
    assert vol_target({"c": 1.0}, rets, 0.12) == {"c": 1.0}  # zero-vol basket is left alone
    rets["d"] = np.tile([0.002, -0.002], 40)  # ~3% annualised: never levered up
    assert vol_target({"d": 1.0}, rets, 0.12) == {"d": 1.0}
    half = vol_target({"a": 0.25, "b": 0.25}, rets, 0.12)  # a half-size sleeve frees half as much
    assert half["liquid"] == pytest.approx(0.5 * (1 - k))
    rets.iloc[:20] = 0.5  # a shock older than 60 sessions does not count
    assert vol_target({"a": 0.5, "b": 0.5}, rets, 0.12) == pytest.approx(w)


def test_regime_ladder_uses_trend_breadth_and_stress():
    assert regime_label(True, True, False) == 1
    assert regime_label(True, False, False) == 2 and regime_label(True, True, True) == 2
    assert regime_label(False, True, False) == 3 and regime_label(False, False, False) == 3
    assert regime_label(False, True, True) == 4


def test_held_label_needs_two_signals_in_a_row_to_switch():
    assert held_label([1, 3, 1, 3, 3, 4, 3]) == [1, 1, 1, 1, 3, 3, 3]
    assert held_label([2, 2, 4, 4]) == [2, 2, 2, 4]
