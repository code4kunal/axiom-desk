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
