"""Checks for the strong-stock dip module (pure logic, no network)."""

import numpy as np
from dip import dip_exit, flag_ok, rsi


def _wilder(x, n):
    d = np.diff(x)
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    out = np.full(len(x), np.nan)
    au, ad = up[:n].mean(), dn[:n].mean()
    out[n] = 100 - 100 / (1 + au / ad) if ad else 100.0
    for i in range(n + 1, len(x)):
        au = (au * (n - 1) + up[i - 1]) / n
        ad = (ad * (n - 1) + dn[i - 1]) / n
        out[i] = 100 - 100 / (1 + au / ad) if ad else 100.0
    return out


def test_rsi_matches_wilder_and_is_causal():
    x = 100 + np.cumsum(np.random.default_rng(3).normal(0, 1, 300))
    for n in (2, 14):
        assert np.allclose(rsi(x, n), _wilder(x, n), equal_nan=True)
        assert np.allclose(rsi(x[:120], n), rsi(x, n)[:120], equal_nan=True)


def _bars(closes):
    c = np.array(closes, float)
    return c, c + 1, c - 1, c  # op, hi, lo, cl


def test_dip_exit_next_open_after_close_above_sma5():
    op, hi, lo, cl = _bars([100, 99, 101, 102])
    sma5 = np.array([101, 100.5, 100.5, 101])
    atr = np.full(4, 2.0)
    assert dip_exit(op, hi, lo, cl, sma5, atr, 0) == (3, 102.0, "sma5")


def test_dip_exit_time_stop_after_max_hold():
    op, hi, lo, cl = _bars([100] * 14)
    sma5 = np.full(14, 101.0)
    atr = np.full(14, 2.0)
    assert dip_exit(op, hi, lo, cl, sma5, atr, 1, max_hold=10) == (11, 100.0, "time")


def test_dip_exit_wide_stop_intrabar_and_gap():
    sma5 = np.full(4, 200.0)
    atr = np.full(4, 2.0)  # stop = 100 - 2.5 * 2 = 95
    op, hi, lo, cl = (
        np.array(v, float) for v in ([100, 99, 98], [101, 100, 99], [99, 94, 97], [100, 96, 98])
    )
    assert dip_exit(op, hi, lo, cl, sma5[:3], atr[:3], 0) == (1, 95.0, "stop")
    op, hi, lo, cl = (
        np.array(v, float) for v in ([100, 93, 98], [101, 94, 99], [99, 92, 97], [100, 93, 98])
    )
    assert dip_exit(op, hi, lo, cl, sma5[:3], atr[:3], 0) == (1, 93.0, "stop")


def test_dip_exit_open_at_end():
    op, hi, lo, cl = _bars([100, 101, 102])
    assert dip_exit(op, hi, lo, cl, np.full(3, 200.0), np.full(3, 2.0), 0) == (
        2,
        102.0,
        "open_at_end",
    )


def test_flag_needs_pole_and_shallow_pullback():
    # 30 bars rising 100 -> 130 (pole 30%), then 5 bars easing to 125 (17% of the pole)
    lo = np.r_[np.linspace(99, 129, 30), [127, 126, 125, 124.5, 124]]
    hi = lo + 1
    t = len(lo) - 1
    assert flag_ok(hi, lo, t)
    deep = lo.copy()
    deep[-1] = 115  # pullback 50% of the pole
    assert not flag_ok(hi, deep, t)
    weak = np.r_[np.linspace(99, 109, 30), [108.5, 108.3, 108.2, 108.1, 108]]  # pole 11%, shallow
    assert not flag_ok(weak + 1, weak, t)
    fresh = np.r_[np.linspace(99, 129, 33), [128, 127.5]]  # high only 2 bars ago
    assert not flag_ok(fresh + 1, fresh, t)


def test_dip_exit_prev_high_rule():
    op, hi, lo, cl = _bars([100, 98, 99.5, 100.5, 101])  # bar 2 closes 99.5 > bar 1 high 99
    args = (op, hi, lo, cl, np.full(5, 200.0), np.full(5, 2.0), 1)
    assert dip_exit(*args, rule="prev_high") == (3, 100.5, "prev_high")
    assert dip_exit(*args) == (4, 101.0, "open_at_end")
