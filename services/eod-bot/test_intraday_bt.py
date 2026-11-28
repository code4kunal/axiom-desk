import backtest as bt
import intraday_bt as ib
import numpy as np
import pandas as pd
import pytest

E, S, T = 101.0, 99.0, 107.0  # risk 2
COST_R = ib.COST * E / 2


def bars15(*rows: tuple[float, float, float]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["open", "high", "low"])


def daily(*rows: tuple[float, float, float, float]):
    a = np.array(rows, float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]


DAY0 = daily((100, 102, 99.5, 101.5), (101.5, 102, 100.5, 101.5))  # d = 0, then one more session


def test_no_fill_when_entry_never_trades():
    o, h, lo, c = DAY0
    assert ib.simulate(bars15((100, 100.9, 99.8)), o, h, lo, c, 0, E, S, T) is None


def test_fill_then_target_same_day():
    o, h, lo, c = DAY0
    tr = ib.simulate(bars15((100.5, 101.5, 100.2), (102, 107.5, 101.8)), o, h, lo, c, 0, E, S, T)
    assert tr is not None and tr["entry"] == E and tr["exit"] == T
    assert tr["r"] == pytest.approx(3 - COST_R) and tr["exit_i"] == 0


def test_fill_bar_that_touches_stop_is_a_stop_out_and_gap_fills_at_open():
    o, h, lo, c = DAY0
    tr = ib.simulate(bars15((100.5, 101.5, 98.9)), o, h, lo, c, 0, E, S, T)
    assert tr is not None and tr["r"] == pytest.approx(-1 - COST_R)
    tr = ib.simulate(bars15((100, 100.5, 99.9), (102, 102.5, 101.5)), o, h, lo, c, 0, E, S, T)
    assert tr is not None and tr["entry"] == 102  # gapped through entry between bars


def test_gap_down_next_day_exits_at_open():
    o, h, lo, c = daily((100, 102, 99.5, 101.5), (97, 98, 96, 97), (97, 98, 96, 97))
    tr = ib.simulate(bars15((100.5, 101.5, 100.2)), o, h, lo, c, 0, E, S, T)
    assert tr is not None and tr["exit"] == 97 and tr["exit_i"] == 1


def test_jump_trail_locks_breakeven_after_1r_but_fixed_rides_to_stop():
    # day 1 high 103.5 = +1.25R -> jump stop to 101; day 2 low 98.5
    o, h, lo, c = daily((100, 102, 99.5, 101.5), (101.5, 103.5, 101.2, 103), (103, 103, 98.5, 99))
    day = bars15((100.5, 101.5, 100.2))
    fixed = ib.simulate(day, o, h, lo, c, 0, E, S, T, "fixed")
    jump = ib.simulate(day, o, h, lo, c, 0, E, S, T, "jump")
    assert fixed is not None and fixed["exit"] == S
    assert jump is not None and jump["exit"] == E and jump["r"] == pytest.approx(-COST_R)


def test_jump_stop_steps_whole_jumps_only():
    assert ib.jump_stop(99, 101, 2, 102.9) == 99
    assert ib.jump_stop(99, 101, 2, 103.0) == 101
    assert ib.jump_stop(99, 101, 2, 105.5) == 103


def test_time_stop_after_max_hold():
    flat = [(101.5, 102, 100.5, 101.5)] * (bt.MAX_HOLD + 5)
    o, h, lo, c = daily(*flat)
    tr = ib.simulate(bars15((100.5, 101.5, 100.2)), o, h, lo, c, 0, E, S, T)
    assert tr is not None and tr["exit_i"] == bt.MAX_HOLD - 1 and not tr["open"]


def test_no_overlap_keeps_one_position_per_symbol():
    res = pd.DataFrame(
        {
            "variant": "v",
            "mode": "fixed",
            "symbol": ["A", "A", "A", "B"],
            "status": "traded",
            "day": ["2025-01-01", "2025-01-02", "2025-01-09", "2025-01-02"],
            "fill_i": [10, 11, 20, 11],
            "exit_i": [15, 12, 25, 12],
        }
    )
    kept = ib.no_overlap(res)
    assert sorted(zip(kept["symbol"], kept["fill_i"], strict=True)) == [
        ("A", 10),
        ("A", 20),
        ("B", 11),
    ]


def test_same_scale_rejects_split_adjusted_vendor_bars():
    assert ib.same_scale(314.5, 315.0)
    assert not ib.same_scale(314.5, 471.0)  # HINDPETRO Apr 2024: Dhan adjusted for a 1:2 bonus


def test_hold_modes_ride_past_target_and_time_stop_until_trail_hits():
    # rally to +10R over 60 sessions (past MAX_HOLD), then a collapse to 100
    up = [(101.5 + k / 2, 102 + k / 2, 101 + k / 2, 101.5 + k / 2) for k in range(60)]
    o, h, lo, c = daily(
        (100, 102, 99.5, 101.5), *up, (131, 131, 100, 100)
    )  # opens above trail, then breaks it
    day = bars15((100.5, 101.5, 100.2))
    fixed = ib.simulate(day, o, h, lo, c, 0, E, S, T, "fixed")
    assert fixed is not None and fixed["exit"] == T
    for mode in ("jump-hold", "low10-hold"):
        tr = ib.simulate(day, o, h, lo, c, 0, E, S, T, mode)
        assert tr is not None and tr["exit_i"] == 61 and tr["exit"] > T and not tr["open"], mode


def test_low10_hold_trails_the_10_session_low_only_after_plus_1r():
    # day 1 closes +0.75R with low 100 (no trail yet); day 2 closes +1.5R -> stop = min low = 100.5
    o, h, lo, c = daily(
        (100, 102, 99.5, 101.5),
        (101.5, 102.6, 100.8, 102.5),
        (102.5, 104.5, 100.5, 104),
        (104, 104, 100.4, 101),
    )
    tr = ib.simulate(bars15((100.5, 101.5, 100.2)), o, h, lo, c, 0, E, S, T, "low10-hold")
    assert tr is not None and tr["exit"] == 100.5 and tr["exit_i"] == 3


def test_gap_prefilter_keeps_only_days_that_opened_near_a_small_gap_up() -> None:
    df = pd.DataFrame(
        {
            "date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
            "open": [100.0, 101.0, 110.0, 108.0],
            "close": [100.0, 105.0, 108.0, 109.0],
        }
    )
    setups = pd.DataFrame(
        {"symbol": ["X", "X", "X"], "day": ["2024-01-02", "2024-01-03", "2024-01-04"]}
    )
    # +1% gap kept, +4.8% gap dropped, flat open kept (inside the loose band)
    assert ib.gap_candidates(setups, {"X": df})["day"].tolist() == ["2024-01-02", "2024-01-04"]


def test_with_retry_backs_off_on_rate_limit_only() -> None:
    import dhan_io

    waits: list[float] = []
    calls = iter([dhan_io.DhanError({"error_code": "DH-904"})] * 2 + [None])

    def call() -> pd.DataFrame:
        e = next(calls)
        if e:
            raise e
        return pd.DataFrame({"x": [1]})

    assert len(ib.with_retry(call, sleep=waits.append)) == 1
    assert waits == [1.0, 2.0]

    def bad() -> pd.DataFrame:
        raise dhan_io.DhanError({"error_code": "DH-905"})

    with pytest.raises(dhan_io.DhanError):
        ib.with_retry(bad, sleep=waits.append)
    assert waits == [1.0, 2.0]  # non-rate-limit errors are not retried

    def always() -> pd.DataFrame:
        raise dhan_io.DhanError({"error_code": "DH-904"})

    with pytest.raises(dhan_io.DhanError):
        ib.with_retry(always, tries=3, sleep=waits.append)
    assert waits == [1.0, 2.0, 1.0, 2.0]  # gives up after the last try, no final sleep
