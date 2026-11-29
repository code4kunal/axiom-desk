from collections.abc import Sequence
from typing import Any

import backtest as bt
import numpy as np
import numpy.typing as npt
import pytest

Bar = tuple[float, float, float, float]


def bars(rows: Sequence[Bar]) -> tuple[bt.FloatArray, bt.FloatArray, bt.FloatArray, bt.FloatArray]:
    """rows: (open, high, low, close) per session; signal is on bar 0."""
    a = np.array(rows, float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]


def filled(tr: bt.Trade | None) -> bt.Trade:
    assert tr is not None, "expected a filled trade"
    return tr


def test_target_hit_is_plus_3r():
    o, h, lo, c = bars([(100, 100, 99, 100), (100, 101, 99.5, 100.5), (101, 107, 100.5, 106)])
    tr = filled(bt.simulate(o, h, lo, c, 0, entry=101, stop=99, target=107))
    assert tr["entry"] == 101 and tr["exit"] == 107 and tr["r"] == pytest.approx(3.0)


def test_stop_checked_before_target_on_same_bar():
    o, h, lo, c = bars([(100, 100, 99, 100), (100, 101, 99.5, 100.5), (101, 108, 98, 100)])
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))["r"] == pytest.approx(-1.0)


def test_gap_down_through_stop_exits_at_open():
    o, h, lo, c = bars([(100, 100, 99, 100), (101, 102, 100.5, 101.5), (97, 98, 96, 97)])
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))["r"] == pytest.approx(-2.0)


def test_gap_up_fills_at_open_and_never_filled_is_none():
    o, h, lo, c = bars(
        [(100, 100, 99, 100), (103, 104, 102.5, 103.5)] + [(103.5, 103.6, 103.4, 103.5)] * 3
    )
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))["entry"] == 103
    o, h, lo, c = bars([(100, 100, 99, 100)] * 8)
    assert bt.simulate(o, h, lo, c, 0, 101, 99, 107) is None


def test_trail_rides_trend_past_3r_then_exits_on_trailing_stop():
    up = [
        (100 + i, 101 + i, 99.5 + i, 100.8 + i) for i in range(30)
    ]  # 30-session climb: 10-day-low trail ends far past +3R
    rows = [(100, 100, 99, 100), *up, (110, 110, 100, 100)]  # sharp drop
    o, h, lo, c = bars(rows)
    t3 = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r"))
    tt = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="trail"))
    assert t3["r"] == pytest.approx(3.0)
    assert tt["r"] > 3.0 and tt["exit_i"] == len(c) - 1


def test_time_stop_after_max_hold():
    rows = [(100, 100, 99, 100), (100, 101.5, 100, 101)] + [(101, 101.5, 100.5, 101)] * 60
    rows[50] = (101, 101.5, 95, 96)  # stop hit only after the time stop
    o, h, lo, c = bars(rows)
    tr = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))
    assert tr["exit_i"] - tr["fill_i"] == bt.MAX_HOLD - 1 and not tr["open"]


def test_buy_stop_expires_after_entry_window():
    rows = [(100, 100, 99, 100)] * (bt.ENTRY_WINDOW + 2) + [(101, 103, 100.5, 102)]
    o, h, lo, c = bars(rows)
    assert bt.simulate(o, h, lo, c, 0, 101, 99, 107) is None


def test_no_overlapping_trades_on_one_symbol(monkeypatch: pytest.MonkeyPatch):
    import pandas as pd

    n = 400
    c = 100 * 1.003 ** np.arange(n)
    df = pd.DataFrame({"date": pd.bdate_range("2024-01-01", periods=n).date.astype(str), "open": c,
                       "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e7})  # fmt: skip

    def all_candidates(d: pd.DataFrame) -> npt.NDArray[np.bool_]:
        return np.ones(len(d), bool)

    def every_bar(d: pd.DataFrame, sc: dict[str, Any]) -> dict[str, float]:
        return {"entry": d["close"].iloc[-1] * 1.005, "stop": d["close"].iloc[-1] * 0.97,
                "target": d["close"].iloc[-1] * 1.1}  # fmt: skip

    monkeypatch.setattr(bt, "candidates", all_candidates)
    monkeypatch.setattr(bt.core, "screen_one", every_bar)
    trades, hit_rows = bt.scan_symbol(
        ("X", df, [{"name": "s"}], "2000-01-01", {"rs_rank": np.full(n, 0.5)})
    )
    tr = pd.DataFrame(trades)
    for _, g in tr.groupby("mode"):
        g = g.sort_values("fill")
        assert (g["fill"].iloc[1:].to_numpy() > g["exit_date"].iloc[:-1].to_numpy()).all()
    # journal keeps EVERY match (bars 250..n-2), including ones skipped while a trade is live
    hits = pd.DataFrame(hit_rows)
    assert len(hits) == n - 1 - 250
    assert set(hits["3r_status"]) == {"filled", "position open"}
    assert (hits["3r_status"] == "filled").sum() == (tr["mode"] == "3r").sum()


def test_breakeven_mode_scratches_a_round_trip():
    # fills 101, closes at +1R (103), then falls back through entry
    rows = [
        (100, 100, 99, 100),
        (100, 101.5, 100.5, 101.2),
        (101.5, 103.5, 101.5, 103.2),
        (103, 103, 98, 98.5),
    ]
    o, h, lo, c = bars(rows)
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r"))["r"] == pytest.approx(-1.0)
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="be"))["r"] == pytest.approx(0.0)


def test_ema_mode_exits_on_close_below_ema_and_has_no_target():
    rows = [(100, 100, 99, 100), (100, 101.5, 100.5, 101.2), (101.5, 110, 101.5, 109),
            (109, 110, 104, 104.5), (105, 112, 104.8, 111)]  # fmt: skip
    o, h, lo, c = bars(rows)
    ema = np.array([100, 100.5, 102, 106.0, 107])  # day 3 closes 104.5 < 106
    tr = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="ema", ema=ema))
    assert tr["exit_i"] == 3 and tr["exit"] == 104.5  # 110 high did not trigger a 3R target exit


def test_confirm_entry_buys_the_close_only_on_volume():
    c = np.array([100, 101.5, 102.0, 102.5])
    v = np.array([1000, 1200, 2000, 900])
    assert (
        bt.confirm_fill(c, v, np.full(4, 1000.0), 0, 101, np.full(4, 100.0), 99) == 2
    )  # day 1 closes above on only 1.2x volume


def test_confirm_entry_cancelled_when_the_stop_trades_first():
    c = np.array([100, 100.5, 102.0, 102.5])
    v = np.array([1000, 1000, 2000, 2000])
    lo = np.array([99.5, 98.5, 101.0, 102.0])  # day 1 trades through the 99 stop
    assert bt.confirm_fill(c, v, np.full(4, 1000.0), 0, 101, lo, 99) is None


def test_confirm_fill_bar_low_cannot_stop_out():
    """Bought at the close: that session's earlier low is not a stop hit."""
    o, h, lo, c = bars([(100, 100, 99, 100), (100, 103, 98, 102), (102, 115, 101.5, 114)])
    tr = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="confirm", close_fill=1))
    assert tr["entry"] == 102 and tr["r"] == pytest.approx(3.0)


def test_target_hit_on_last_bar_is_closed_not_open():
    o, h, lo, c = bars([(100, 100, 99, 100), (100, 101, 99.5, 100.5), (101, 107, 100.5, 106)])
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))["open"] is False


def test_trail_locks_stop_once_close_reaches_plus_1r():
    # risk 2: day 2 closes 103.5 (+1.25R) -> trail to the 100.5 low; drop exits -0.25R, not -1R
    rows = [(100, 100, 99, 100), (100, 101.5, 100.5, 101.2), (101.5, 104, 101.5, 103.5),
            (103, 103, 97, 97.5)]  # fmt: skip
    o, h, lo, c = bars(rows)
    tr = bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="trail")
    assert tr is not None and tr["r"] == pytest.approx(-0.25)


def test_entry_at_or_below_stop_is_no_trade():
    o, h, lo, c = bars([(100, 100, 99, 100), (100, 101.5, 100.5, 101.2)] * 2)
    assert bt.simulate(o, h, lo, c, 0, entry=99, stop=99, target=107) is None


def test_trail_long_rides_past_the_40_session_time_stop():
    up = [(100 + i / 2, 101 + i / 2, 99.5 + i / 2, 100.8 + i / 2) for i in range(80)]
    rows = [(100, 100, 99, 100), *up, (140, 140, 120, 120)]  # 80-session climb, then a break
    o, h, lo, c = bars(rows)
    short = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="trail"))
    long = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="trail_long"))
    assert short["exit_i"] == bt.MAX_HOLD  # time stop: fill on bar 1, 40 sessions
    assert long["exit_i"] == len(c) - 1 and long["r"] > short["r"] and not long["open"]


def test_trail_long_still_running_at_data_end_is_open():
    up = [(100 + i / 2, 101 + i / 2, 99.5 + i / 2, 100.8 + i / 2) for i in range(60)]
    o, h, lo, c = bars([(100, 100, 99, 100), *up])
    tr = filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="trail_long"))
    assert tr["exit_i"] == len(c) - 1 and tr["open"]


def test_buy_stop_cancelled_when_stop_trades_before_entry():
    # signal bar 0; bar 1 trades down through the stop (99) without reaching entry (101);
    # bar 2 rallies through entry -> stale order must NOT fill
    o, h, lo, c = bars([(100, 100, 99.5, 100), (100, 100.5, 98.5, 99), (99, 102, 99, 101.5)])
    assert bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r") is None


def test_fill_bar_touching_entry_and_stop_never_survives():
    # bar 1 opens below entry, low 98.8 (< stop 99), high 101.2 triggers, closes 100.5 > stop:
    # low first = order cancelled, high first = stopped; either way no live trade -> book -1R
    rows = [(100, 100, 99.5, 100), (100, 101.2, 98.8, 100.5), (100.5, 107.5, 100.4, 107)]
    o, h, lo, c = bars(rows)
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r"))["r"] == pytest.approx(-1.0)
    # same bar closing below the stop: the stop was hit after entry
    o, h, lo, c = bars([(100, 100, 99.5, 100), (100, 101.2, 98.8, 98.9), (99, 107.5, 99, 107)])
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r"))["r"] == pytest.approx(-1.0)
    # gap fill at the open (open >= entry): the low came after entry -> stopped
    o, h, lo, c = bars([(100, 100, 99.5, 100), (101.5, 102, 98.8, 100.5), (100.5, 108, 100, 107)])
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107, mode="3r"))["exit"] == 99


def test_exit_reason_names_what_closed_the_trade() -> None:
    # bar 0 signal; bar 1 fills at 101; bar 2 tags 107 = 3R target
    o, h, lo, c = (np.array(x, float) for x in ([100, 100, 104], [100, 102, 108], [99.5, 100, 103],
                                                 [100, 101.5, 106]))  # fmt: skip
    assert filled(bt.simulate(o, h, lo, c, 0, 101, 99, 107))["why"] == "target"
    lo2 = lo.copy()
    lo2[2] = 98
    assert filled(bt.simulate(o, h, lo2, c, 0, 101, 99, 107))["why"] == "stop"


def test_setups_with_a_stop_under_one_percent_are_journaled_not_traded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pandas as pd

    n = 300
    c = 100 * 1.003 ** np.arange(n)
    df = pd.DataFrame(
        {
            "date": pd.bdate_range("2024-01-01", periods=n).date.astype(str),
            "open": c,
            "high": c * 1.01,
            "low": c * 0.99,
            "close": c,
            "volume": 1e7,
        }
    )

    def tight(d: pd.DataFrame, sc: dict[str, Any]) -> dict[str, float]:
        px = d["close"].iloc[-1]
        return {"entry": px * 1.005, "stop": px * 1.0, "target": px * 1.02}  # 0.5% stop

    def every(d: pd.DataFrame) -> npt.NDArray[np.bool_]:
        return np.ones(len(d), bool)

    monkeypatch.setattr(bt, "candidates", every)
    monkeypatch.setattr(bt.core, "screen_one", tight)
    trades, hits = bt.scan_symbol(("X", df, [{"name": "s"}], "2000-01-01", {}))
    assert trades == []
    assert {h["3r_status"] for h in hits} == {"stop too tight"}


def test_partial_mode_banks_half_at_2r_then_scratches_the_rest_at_entry():
    # fills 101 (risk 2); bar 2 tags 105 = +2R, half sold, stop to 101; bar 3 falls through 101
    rows = [(100, 100, 99, 100), (100, 101.5, 100.5, 101.2), (102, 105.5, 101.8, 105),
            (104, 104, 100, 100.5)]  # fmt: skip
    tr = filled(bt.simulate(*bars(rows), 0, 101, 99, 107, mode="partial"))
    assert tr["r"] == pytest.approx(0.5 * 2 + 0.5 * 0)
    assert tr["why"] == "half at +2R, rest: breakeven stop"


def test_partial_mode_takes_the_full_loss_when_stopped_before_2r():
    rows = [(100, 100, 99, 100), (100, 101.5, 100.5, 101.2), (101, 102, 98, 98.5)]
    tr = filled(bt.simulate(*bars(rows), 0, 101, 99, 107, mode="partial"))
    assert tr["r"] == pytest.approx(-1.0) and tr["why"] == "stop"


def test_partial_mode_trails_the_runner_on_the_10_day_low():
    # +2R on bar 2, then 12 rising bars lift the 10-day low above entry; exit on the break
    up = [(102 + k, 104 + k, 101.9 + k, 103.5 + k) for k in range(13)]
    rows = [(100, 100, 99, 100), (100, 101.5, 100.5, 101.2), (102, 105.5, 101.8, 105), *up,
            (110, 110, 90, 91)]  # fmt: skip
    tr = filled(bt.simulate(*bars(rows), 0, 101, 99, 107, mode="partial"))
    stop = min(r[2] for r in rows[-11:-1])  # 10-day low before the break bar
    assert tr["exit"] == pytest.approx(stop)
    assert tr["r"] == pytest.approx(0.5 * 2 + 0.5 * (stop - 101) / 2)
    assert tr["why"] == "half at +2R, rest: trailing stop"
