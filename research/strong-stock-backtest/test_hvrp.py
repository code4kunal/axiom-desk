"""Self-checks for the pure signal/exit logic. Run: see README "Reproduce"."""

import numpy as np
import pytest
from hvrp import (
    Params,
    dema,
    pivot_lows,
    scan_stock,
    simulate_exits,
    simulate_exits_dema,
    strong_start_trade,
    volume_profile,
)


def test_pivot_lows_are_causal():
    # A pivot at i depends only on bars i-k..i+k, so truncating the series at t
    # must not change any pivot confirmed by t (i + k <= t).
    rng = np.random.default_rng(0)
    lo = 100 + np.cumsum(rng.normal(0, 1, 400))
    full = pivot_lows(lo)
    for t in range(10, 400):
        trunc = pivot_lows(lo[: t + 1])
        assert np.array_equal(trunc[: t - 3 + 1], full[: t - 3 + 1])


def test_pivot_low_needs_k_bars_after():
    lo = np.array([5, 4, 3, 1, 3, 4, 5, 6.0])
    assert pivot_lows(lo).tolist() == [False, False, False, True, False, False, False, False]
    assert not pivot_lows(lo[:6]).any()


def test_pivot_low_ignores_bars_beyond_k():
    # bar i+k+1 is lower, but a pivot at i is decided by i+1..i+k only
    assert pivot_lows(np.array([5, 4, 3, 1, 3, 4, 5, 0.5]))[3]


def test_volume_profile_conserves_volume_and_finds_poc():
    hi = np.array([10, 11, 12, 12, 12, 13.0])
    lo = np.array([9, 10, 11, 11, 11, 12.0])
    cl = np.array([10, 11, 12, 12, 12, 13.0])
    vol = np.array([100, 100, 1000, 1000, 1000, 100.0])
    p = volume_profile(hi, lo, cl, vol, bins=8)
    assert abs(p["vol"].sum() - vol.sum()) < 1e-6
    assert 11 <= p["poc"] <= 12
    assert p["val"] <= p["poc"] <= p["vah"]
    inside = p["vol"][(p["centers"] >= p["val"]) & (p["centers"] <= p["vah"])].sum()
    assert inside >= 0.7 * vol.sum() - 1e-6


def test_volume_profile_zero_range_bar_goes_to_close_bin():
    p = volume_profile(
        np.array([10, 12.0]), np.array([10, 10.0]), np.array([10, 11.0]), np.array([500, 10.0]), 4
    )
    assert abs(p["vol"].sum() - 510) < 1e-6
    assert p["vol"][0] >= 500


def _bars(rows):
    a = np.array(rows, float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]


def _exits(rows, val=96.0):
    op, hi, lo, cl = _bars(rows)
    return simulate_exits(op, hi, lo, cl, np.zeros(len(rows), bool), 0, 95, 110, 120, val)


def test_gap_through_stop_fills_at_open():
    assert _exits([[100, 101, 99, 100], [90, 91, 88, 89]]) == [(1, 1.0, 90.0, "stop")]


def test_same_bar_stop_and_target_stop_wins():
    assert _exits([[100, 101, 99, 100], [100, 115, 94, 100]]) == [(1, 1.0, 95.0, "stop")]


def test_scaled_targets_then_runner_stopped():
    ex = _exits(
        [[100, 101, 99, 100], [101, 111, 100, 109], [109, 121, 108, 118], [118, 118, 90, 92]]
    )
    assert ex[0] == (1, 0.4, 110.0, "tp1")
    assert ex[1] == (2, 0.4, 120.0, "tp2")
    assert ex[2][0] == 3 and abs(ex[2][1] - 0.2) < 1e-9 and ex[2][2] == 95.0


def test_invalidation_two_closes_below_val_exits_next_open():
    ex = _exits(
        [[100, 101, 99, 100], [99, 100, 97, 97.5], [97, 98, 96.5, 97], [97.2, 99, 96, 98]],
        val=98.0,
    )
    assert ex == [(3, 1.0, 97.2, "invalidation")]


def _textbook():
    # base, swing low, 35% advance with volume high in the range, quiet pullback, POC reclaim
    n_base, n_adv = 40, 30
    c = [100.0] * (n_base - 6) + [99, 98, 97, 96, 95, 96]
    c += list(np.linspace(96, 130, n_adv))
    c += list(np.linspace(129, 116, 10))
    c += [122, 126, 129, 130, 131, 132, 133, 134, 135, 136]  # reclaims POC (~128) in 3 bars
    cl = np.array(c)
    op = np.r_[cl[0], cl[:-1]]
    hi = np.maximum(op, cl) * 1.005
    lo = np.minimum(op, cl) * 0.995
    vol = np.full(len(cl), 1e6)
    vol[n_base + 18 : n_base + n_adv] = 5e6
    vol[n_base + n_adv : n_base + n_adv + 12] = 3e5
    return op, hi, lo, cl, vol


def test_scan_finds_textbook_setup_without_future_bars():
    op, hi, lo, cl, vol = _textbook()
    n = len(cl)
    p = Params(min_bars=0, rr_min=0.0)
    cands = scan_stock(op, hi, lo, cl, vol, np.full(n, 100.0), np.ones(n, bool), p)
    assert cands, "expected a reclaim signal"
    sig = cands[0]
    t = sig["t"]
    cut = scan_stock(
        op[: t + 2],
        hi[: t + 2],
        lo[: t + 2],
        cl[: t + 2],
        vol[: t + 2],
        np.full(t + 2, 100.0),
        np.ones(t + 2, bool),
        p,
    )
    assert cut and cut[0]["t"] == t and abs(cut[0]["stop"] - sig["stop"]) < 1e-9
    assert sig["entry"] == op[t + 1] and sig["stop"] < sig["entry"] < sig["tp1"]


def test_no_signal_when_close_never_crosses_back_above_level():
    # pullback depth comes from one long lower wick; closes never leave the POC, so no reclaim
    op, hi, lo, cl, vol = _textbook()
    pb = slice(70, 90)
    cl[pb] = 129.0
    op[pb] = 129.0
    hi[pb] = 129.5
    lo[pb] = 128.5
    lo[72] = 116.0
    n = len(cl)
    p = Params(min_bars=0, rr_min=0.0)
    assert scan_stock(op, hi, lo, cl, vol, np.full(n, 100.0), np.ones(n, bool), p) == []


def test_time_stop_exits_next_open_when_tp1_never_hit():
    assert _exits([[100, 101, 99, 100]] * 23) == [(21, 1.0, 100.0, "time")]


def test_position_alive_on_last_bar_is_open_at_end():
    assert _exits([[100, 101, 99, 100]] * 3) == [(2, 1.0, 100.0, "open_at_end")]


def test_target_gap_fills_at_open():
    assert _exits([[100, 101, 99, 100], [112, 113, 111, 112]])[0] == (1, 0.4, 112.0, "tp1")


def test_runner_trails_confirmed_swing_low_after_tp2():
    rows = [[100, 101, 99, 100], [101, 121, 100, 118], [118, 119, 108, 110], [110, 111, 105, 108],
            [108, 112, 107, 111], [111, 113, 109, 112], [112, 114, 110, 113], [113, 114, 111, 112],
            [112, 112, 100, 101]]  # fmt: skip
    op, hi, lo, cl = _bars(rows)
    piv = np.zeros(len(rows), bool)
    piv[3] = True  # usable from bar 3 + k + 1 = 7
    ex = simulate_exits(op, hi, lo, cl, piv, 0, 95, 110, 120, 96.0)
    assert [x[3] for x in ex] == ["tp1", "tp2", "trail"]
    assert ex[-1][0] == 8 and ex[-1][2] == 105.0 and abs(ex[-1][1] - 0.2) < 1e-9


GATES = {
    "poc_upper": {"poc_pos": 0.99},
    "advance_size": {"adv_min": 0.5},
    "retracement_band": {"retr": (0.1, 0.2)},
    "volume_contraction": {"contraction": 0.01},
    "gap_guard": {"gap_guard": 0.9},
    "reward_risk": {"rr_min": 100.0},
    "stop_below_entry": {"atr_buf": -100.0},
    "val_defended": {"max_below": 0},
}


@pytest.mark.parametrize("gate", GATES)
def test_each_gate_alone_rejects_the_textbook_setup(gate):
    op, hi, lo, cl, vol = _textbook()
    n = len(cl)
    p = Params(**{"min_bars": 0, "rr_min": 0.0, **GATES[gate]})
    assert scan_stock(op, hi, lo, cl, vol, np.full(n, 100.0), np.ones(n, bool), p) == []


def test_ineligible_bar_cannot_signal():
    op, hi, lo, cl, vol = _textbook()
    n = len(cl)
    p = Params(min_bars=0, rr_min=0.0)
    assert scan_stock(op, hi, lo, cl, vol, np.full(n, 100.0), np.zeros(n, bool), p) == []


def test_dema_matches_definition_and_is_causal():
    x = 100 + np.cumsum(np.random.default_rng(1).normal(0, 1, 300))
    a = 2 / 11
    e1 = np.empty_like(x)
    e1[0] = x[0]
    for i in range(1, len(x)):
        e1[i] = a * x[i] + (1 - a) * e1[i - 1]
    e2 = np.empty_like(x)
    e2[0] = e1[0]
    for i in range(1, len(x)):
        e2[i] = a * e1[i] + (1 - a) * e2[i - 1]
    assert np.allclose(dema(x, 10), 2 * e1 - e2)
    assert np.allclose(dema(x[:150], 10), dema(x, 10)[:150])


def _dema_exits(rows, dm):
    op, _, lo, cl = _bars(rows)
    return simulate_exits_dema(op, lo, cl, 0, 95.0, np.array(dm, float))


def test_dema_trail_exits_next_open_after_close_below():
    rows = [[100, 102, 99, 101], [101, 106, 100, 105], [105, 106, 101, 102], [101.5, 103, 100, 102]]
    assert _dema_exits(rows, [99, 101, 103, 103]) == [(3, 1.0, 101.5, "dema")]


def test_dema_trail_initial_stop_still_wins():
    rows = [[100, 102, 99, 101], [99, 100, 94, 96]]
    assert _dema_exits(rows, [99, 99]) == [(1, 1.0, 95.0, "stop")]


def test_dema_trail_open_at_end():
    rows = [[100, 102, 99, 101], [101, 106, 100, 105]]
    assert _dema_exits(rows, [99, 100]) == [(1, 1.0, 105.0, "open_at_end")]


def test_dema_trail_gap_through_stop_fills_at_open():
    assert _dema_exits([[100, 102, 99, 101], [90, 91, 88, 89]], [99, 99]) == [
        (1, 1.0, 90.0, "stop")
    ]


# strong start: day b opens >= prior close and its first hour closes above its open; buy
# the first later hourly bar that breaks the first-hour high; stop = that entry bar's low
# (live from the next bar). Exit: stop, or close of day b + horizon, else open at the end.
def _ss(daily, hourly, t=0, wait=10, horizon=None):
    a = np.array(daily, float)
    hb = [None if h is None else np.array(h, float) for h in hourly]
    return strong_start_trade(a[:, 0], a[:, 1], a[:, 2], hb, t, wait, horizon)


SS_DAY = [[100.5, 101.5, 100, 101], [101, 102, 100.8, 102]]  # trigger 101.5, entry bar low 100.8


def test_strong_start_gap_down_day_is_skipped():
    hourly = [None, [[99, 103, 98, 102], [102, 104, 101, 103]]]
    assert _ss([[100, 99, 100], [99, 98, 103]], hourly) is None


def test_strong_start_fills_at_first_hour_high_stop_is_entry_bar_low():
    daily = [[100, 99, 100], [100.5, 100, 102], [102, 101.5, 104], [104, 100, 100.5]]
    tr = _ss(daily, [None, SS_DAY, None, None])
    assert (tr["e"], tr["entry"], tr["stop"]) == (1, 101.5, 100.8)
    assert (tr["x"], tr["exit"], tr["reason"]) == (3, 100.8, "stop")


def test_strong_start_breakout_bar_gapping_above_trigger_fills_at_its_open():
    daily = [[100, 99, 100], [100.5, 100, 103], [103, 102, 103]]
    hourly = [None, [[100.5, 101.5, 100, 101], [102, 103, 101.8, 103]], None]
    tr = _ss(daily, hourly)
    assert (tr["entry"], tr["stop"], tr["reason"]) == (102.0, 101.8, "open_at_end")


def test_strong_start_same_day_stop_after_entry():
    daily = [[100, 99, 100], [100.5, 99, 99.5], [99, 98, 98]]
    hourly = [None, [*SS_DAY, [101.5, 101.6, 99, 99.5]], None]
    assert _ss(daily, hourly)["x"] == 1 and _ss(daily, hourly)["exit"] == 100.8


def test_strong_start_later_gap_through_stop_fills_at_open():
    daily = [[100, 99, 100], [100.5, 100, 102], [97, 96, 97]]
    tr = _ss(daily, [None, SS_DAY, None])
    assert (tr["x"], tr["exit"], tr["reason"]) == (2, 97.0, "stop")


def test_strong_start_time_exit_at_close_of_horizon_day():
    daily = [[100, 99, 100], [100.5, 100, 102], [102, 101, 105], [105, 104, 106], [106, 90, 91]]
    tr = _ss(daily, [None, SS_DAY, None, None, None], horizon=2)
    assert (tr["x"], tr["exit"], tr["reason"]) == (3, 106.0, "time")


def test_strong_start_waits_only_within_window():
    weak = [[100, 101, 99.5, 99.8], [99.8, 101.5, 99.6, 101.2]]  # red first hour, later break
    daily = [[100, 99, 100]] * 4
    hourly = [None, weak, weak, SS_DAY]
    assert _ss(daily, hourly, wait=2) is None
    assert _ss(daily, hourly, wait=3)["e"] == 3


# strict strong start: open in [prior close, +3%], open in the bottom 25% of the first-hour
# range, first-hour close in its top 30% and >= +0.5% over the prior close, break by bar 3.
def _sss(hour_rows, prev_close=100.0, horizon=None):
    daily = np.array([[prev_close, prev_close - 1, prev_close], [100.2, 99, 103], [103, 102, 103]])
    hb = [None, np.array(hour_rows, float), None]
    return strong_start_trade(daily[:, 0], daily[:, 1], daily[:, 2], hb, 0, 10, horizon, True)


STRICT_OK = [[100.2, 101.4, 100.0, 101.3], [101.3, 102, 101.1, 101.9]]


def test_strict_strong_start_accepts_a_clean_day():
    tr = _sss(STRICT_OK)
    assert (tr["entry"], tr["stop"]) == (101.4, 101.1)


def test_strict_rejects_gap_above_3pct():
    rows = [[103.5, 105, 103.4, 104.9], [104.9, 105.5, 104.7, 105.4]]
    assert _sss(rows) is None


def test_strict_rejects_open_far_above_first_hour_low():
    rows = [[100.8, 101.4, 100.0, 101.3], [101.3, 102, 101.1, 101.9]]  # open at 57% of range
    assert _sss(rows) is None


def test_strict_rejects_weak_first_hour_close():
    rows = [[100.2, 101.4, 100.0, 100.9], [100.9, 102, 100.8, 101.9]]  # close at 64% of range
    assert _sss(rows) is None


def test_strict_rejects_first_hour_gain_under_half_pct():
    rows = [[100.05, 100.5, 100.0, 100.45], [100.45, 101, 100.4, 100.9]]  # +0.45% on the close
    assert _sss(rows) is None


def test_strict_rejects_late_breakout():
    flat = [101.3, 101.35, 101.1, 101.3]
    rows = [STRICT_OK[0], flat, flat, flat, [101.3, 102, 101.2, 101.9]]  # breaks in bar 4
    assert _sss(rows) is None
    assert _sss([STRICT_OK[0], flat, flat, [101.3, 102, 101.2, 101.9]])["entry"] == 101.4


# wider stops on the loose entry: session low at entry, prior-day low, entry - 1 x ATR(prior day)
def _wide(mode, hourly_day, daily_rest, atr_prev=2.0):
    daily = np.array([[100, 98.5, 100], [100.5, 99, 101], *daily_rest], float)
    hb = [None, np.array(hourly_day, float)] + [None] * len(daily_rest)
    atr = np.full(len(daily), atr_prev)
    return strong_start_trade(
        daily[:, 0], daily[:, 1], daily[:, 2], hb, 0, 10, None, False, mode, atr
    )


WIDE_DAY = [[100.5, 101.5, 100.0, 101], [101, 102, 100.8, 102]]  # session low 100.0


def test_wide_stop_levels():
    rest = [[102, 101, 102]]
    assert _wide("entry_bar", WIDE_DAY, rest)["stop"] == 100.8
    assert _wide("session_low", WIDE_DAY, rest)["stop"] == 100.0
    assert _wide("prior_day_low", WIDE_DAY, rest)["stop"] == 98.5
    assert _wide("atr", WIDE_DAY, rest)["stop"] == 101.5 - 2.0


def test_wide_stop_survives_dip_that_hits_entry_bar_low():
    rest = [[101, 100.2, 101.5], [101.5, 101, 104]]  # dips to 100.2 next day
    assert _wide("entry_bar", WIDE_DAY, rest)["reason"] == "stop"
    assert _wide("session_low", WIDE_DAY, rest)["reason"] == "open_at_end"


def test_entry_bar_below_wider_stop_counts_as_stopped_in_that_bar():
    day = [[100.5, 101.5, 100.0, 101], [101, 102, 98.0, 101.8]]  # entry bar low 98 < 98.5
    tr = _wide("prior_day_low", day, [[102, 101, 102]])
    assert (tr["x"], tr["exit"], tr["reason"]) == (1, 98.5, "stop")


def test_fifteen_minute_opening_range_is_first_four_bars():
    q = np.array(
        [
            [100.2, 100.6, 100.0, 100.5],
            [100.5, 101.0, 100.4, 100.9],
            [100.9, 101.2, 100.8, 101.1],
            [101.1, 101.4, 101.0, 101.3],
            [101.3, 101.3, 101.1, 101.2],
            [101.2, 101.8, 101.15, 101.7],
        ]
    )
    daily = np.array([[100, 99, 100], [100.2, 100, 101.7], [101.7, 101.5, 102]])
    hb = [None, q, None]
    tr = strong_start_trade(daily[:, 0], daily[:, 1], daily[:, 2], hb, 0, or_bars=4)
    assert (tr["entry"], tr["stop"]) == (101.4, 101.15)  # breaks the 4-bar high in bar 6


def test_fifteen_minute_opening_range_must_close_above_open_on_its_last_bar():
    q = np.array(
        [
            [100.2, 100.9, 100.1, 100.8],  # first bar green
            [100.8, 101.0, 100.0, 100.1],
            [100.1, 100.3, 99.9, 100.0],
            [100.0, 100.2, 99.8, 100.1],  # first hour closes below its 100.2 open
            [100.1, 101.5, 100.0, 101.4],
        ]
    )
    daily = np.array([[100, 99, 100], [100.2, 99.8, 101.4], [101.4, 101, 102]])
    hb = [None, q, None]
    assert strong_start_trade(daily[:, 0], daily[:, 1], daily[:, 2], hb, 0, or_bars=4) is None
