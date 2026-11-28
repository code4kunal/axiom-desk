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
    tr = pd.DataFrame(bt.scan_symbol(("X", df, [{"name": "s"}], "2000-01-01", np.full(n, 0.5))))
    for _, g in tr.groupby("mode"):
        g = g.sort_values("fill")
        assert (g["fill"].iloc[1:].to_numpy() > g["exit_date"].iloc[:-1].to_numpy()).all()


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
        bt.confirm_fill(c, v, np.full(4, 1000.0), 0, 101) == 2
    )  # day 1 closes above on only 1.2x volume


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
