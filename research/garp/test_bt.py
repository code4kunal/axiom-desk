import bt
import numpy as np
import pandas as pd


def test_rsi_survives_late_listing():
    rng = np.random.default_rng(0)
    px = 100 * np.cumprod(1 + rng.normal(0, 0.02, 300))
    late = np.concatenate([np.full(100, np.nan), px])
    r = bt.rsi_listed(late)
    assert np.isnan(r[:100]).all()
    assert np.isfinite(r[-100:]).all()
    assert np.allclose(r[100:], bt.rsi_listed(px), equal_nan=True)


def _panel(n, pass_until):
    dates = pd.bdate_range("2020-01-01", periods=n)
    me = pd.Series(dates, index=dates).groupby([dates.year, dates.month]).max().tolist()
    panel = pd.DataFrame({"X": [d <= pass_until for d in me]}, index=pd.DatetimeIndex(me))
    return dates, panel


def test_exit_on_first_failed_month_end():
    n = 500
    dates, panel = _panel(n, pd.Timestamp("2021-06-30"))
    t = np.arange(n, dtype=float)
    cl = 100 + 0.3 * t + 20 * np.sin(t / 8)  # uptrend with wiggles: above SMA200, RSI crosses 50
    cl[:30] = np.nan  # listed after the panel starts
    P = {
        "c": pd.DataFrame({"X": cl}, index=dates),
        "o": pd.DataFrame({"X": cl}, index=dates),
        "ok": pd.DataFrame({"X": True}, index=dates),
        "rs_rank": pd.DataFrame({"X": 0.5}, index=dates),
    }
    tr = bt.trades(P, panel)
    assert len(tr) > 0
    first_fail = panel.index[~panel.X][0]
    nxt = dates[dates.get_loc(first_fail) + 1]
    assert (tr.exit_date <= nxt).all()
    assert (tr[tr.signal_date < first_fail].reason == "screen_fail").all()
    assert (tr.entry_date > tr.signal_date).all()


def test_screen_targets_equal_weight_passing_liquid_only():
    d = pd.Timestamp("2021-01-29")
    panel = pd.DataFrame({"A": [True], "B": [True], "C": [False]}, index=[d])
    P = {"ok": pd.DataFrame({"A": [True], "B": [False], "C": [True]}, index=[d])}
    tg = bt.screen_targets(P, panel)
    assert tg(d) == {"A": 1.0}
    assert tg(pd.Timestamp("2021-01-28")) == {}


def test_ladder_routes_each_regime():
    d1, d2, d3, d4 = pd.bdate_range("2021-01-04", periods=4)
    label = pd.Series([1, 2, 3, 4], [d1, d2, d3, d4])
    tg = bt.ladder_targets(
        lambda sd: {"G": 1.0}, lambda sd: {"A": 1.0}, lambda sd: {"D": 1.0}, label
    )
    assert tg(d1) == {"G": 1.0}
    assert tg(d2) == {"G": 0.5, "A": 0.5}
    assert tg(d3) == {"A": 1.0}
    assert tg(d4) == {"D": 1.0}
