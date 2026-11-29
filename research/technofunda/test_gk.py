import gk
import numpy as np
import pandas as pd


def world():
    """One stock: flat, then a long rise, then a long fall (one up-cross, one down-cross)."""
    d = pd.bdate_range("2019-01-01", periods=700)
    px = np.r_[np.full(250, 100.0), np.linspace(100, 220, 200), np.linspace(220, 90, 250)]
    c = pd.DataFrame({"A": px}, index=d)
    P = {
        "c": c,
        "o": c * 1.001,
        "ok": c > 0,
        "rs_rank": pd.DataFrame({"A": 0.8}, index=d),
    }
    me = pd.Series(d, index=d).groupby([d.year, d.month]).max().tolist()
    panel = pd.DataFrame(True, index=me, columns=["A"])
    S, L = gk.kal_lines(c)
    kn = pd.Series(True, index=d)
    return P, panel, S, L, kn, d


def first(mask, start=0):
    return int(np.flatnonzero(mask[start:])[0]) + start


def test_kal_lines_match_swing_and_warm_up():
    P, _, S, L, _, _d = world()
    v = P["c"]["A"].to_numpy()
    assert S["A"].iloc[: gk.WARMUP].isna().all() and L["A"].iloc[: gk.WARMUP].isna().all()
    assert np.allclose(S["A"].iloc[gk.WARMUP :], gk.swing.kalman(v, 50)[gk.WARMUP :])
    assert np.allclose(L["A"].iloc[gk.WARMUP :], gk.swing.kalman(v, 150)[gk.WARMUP :])
    c = P["c"].copy()
    c.iloc[:100, 0] = np.nan  # listed late: the filter starts at the first close
    S2, _ = gk.kal_lines(c)
    assert S2["A"].iloc[: 100 + gk.WARMUP].isna().all()
    assert np.isclose(S2["A"].iloc[-1], gk.swing.kalman(c["A"].dropna().to_numpy(), 50)[-1])


def test_gk_enters_on_cross_and_exits_on_reverse_cross():
    P, panel, S, L, kn, d = world()
    s, lo = S["A"].to_numpy(), L["A"].to_numpy()
    t = first(s > lo)
    x = first(s < lo, t) + 1
    tr = gk.trades("GK", P, panel, S, L, kn)
    assert len(tr) == 1
    r = tr.iloc[0]
    assert r.signal_date == d[t] and r.entry_date == d[t + 1] and r.entry == P["o"]["A"].iat[t + 1]
    assert r.exit_date == d[x] and r.reason == "cross_down" and r.exit == P["o"]["A"].iat[x]


def test_gkf_trails_below_short_line_first():
    P, panel, S, L, kn, d = world()
    s = S["A"].to_numpy()
    cl = P["c"]["A"].to_numpy()
    gk_exit = gk.trades("GK", P, panel, S, L, kn).iloc[0].exit_date
    r = gk.trades("GKF", P, panel, S, L, kn).iloc[0]
    e = d.get_loc(r.entry_date)
    assert r.reason == "below_short" and r.exit_date == d[first(cl < s, e) + 1]
    assert r.exit_date < gk_exit
    # still trending up after the trail exit: no re-entry until a fresh first day
    assert len(gk.trades("GKF", P, panel, S, L, kn)) == 1


def test_gkn_gate_on_entry_and_exit():
    P, panel, S, L, kn, d = world()
    assert gk.trades("GKN", P, panel, S, L, pd.Series(False, index=d)).empty
    base = gk.trades("GK", P, panel, S, L, kn).iloc[0]
    k = d.get_loc(base.entry_date) + 20
    kn2 = kn.copy()
    kn2.iloc[k:] = False
    r = gk.trades("GKN", P, panel, S, L, kn2).iloc[0]
    assert (
        r.signal_date == base.signal_date and r.reason == "nifty_down" and r.exit_date == d[k + 1]
    )
    assert gk.trades("GK", P, panel, S, L, kn2).iloc[0].reason == "cross_down"  # GK ignores Nifty


def test_screen_fail_exit_and_join_while_trending():
    P, panel, S, L, kn, d = world()
    base = gk.trades("GK", P, panel, S, L, kn).iloc[0]
    fail = next(m for m in panel.index if m > base.entry_date)
    panel2 = panel.copy()
    panel2.loc[fail, "A"] = False
    tr = gk.trades("GK", P, panel2, S, L, kn)
    r = tr.iloc[0]
    assert r.reason == "screen_fail" and r.exit_date == d[d.get_loc(fail) + 1]
    # it passes again next month while still trending up: a fresh first day, bought again
    assert len(tr) == 2 and tr.iloc[1].signal_date == next(m for m in panel.index if m > fail)
    # never a passer before mid-trend: bought the day it joins, not at the cross
    late = panel.copy()
    late.loc[late.index < fail, "A"] = False
    r2 = gk.trades("GK", P, late, S, L, kn).iloc[0]
    assert r2.signal_date == fail and r2.reason == "cross_down"


def test_illiquid_days_block_entry():
    P, panel, S, L, kn, _d = world()
    P["ok"]["A"] = False
    assert gk.trades("GK", P, panel, S, L, kn).empty


def test_half_atr_is_wilder_half_true_range():
    d = pd.bdate_range("2020-01-01", periods=5)
    c = pd.DataFrame({"A": [np.nan, 10.0, 11, 10, 12]}, index=d)
    h, lo = c + 1, c - 1
    b = gk.half_atr(h, lo, c, n=2)["A"]
    tr = [2.0, 2.0, 2.0, 3.0]  # h-l, then max(h-l, |h-pc|, |l-pc|)
    want, x = [], tr[0]
    for k, v in enumerate(tr):
        x = v if k == 0 else x + (v - x) / 2
        want.append(0.5 * x)
    assert np.isnan(b.iloc[0]) and np.allclose(b.iloc[1:], want)


def test_band_blocks_small_crosses_and_holds_inside_band():
    P, panel, S, L, kn, d = world()
    gap = (S["A"] - L["A"]).to_numpy()
    plain = gk.trades("GK", P, panel, S, L, kn).iloc[0]
    k = 5.0  # wide enough to delay both the entry and the exit
    B = pd.DataFrame({"A": k}, index=d)
    r = gk.trades("GKB", P, panel, S, L, kn, B).iloc[0]
    t = first(gap > k)
    x = first(-gap > k, t) + 1
    assert r.signal_date == d[t] > plain.signal_date
    assert r.exit_date == d[x] > plain.exit_date and r.reason == "cross_down"
    assert gk.trades("GKB", P, panel, S, L, kn, pd.DataFrame({"A": 1e9}, index=d)).empty
    assert gk.trades("GK", P, panel, S, L, kn, B).iloc[0].signal_date == plain.signal_date


def test_gkbn_uses_separate_nifty_up_and_down_signals():
    P, panel, S, L, kn, d = world()
    B = pd.DataFrame({"A": 0.0}, index=d)
    base = gk.trades("GKB", P, panel, S, L, kn, B).iloc[0]
    k = d.get_loc(base.entry_date) + 10
    up = pd.Series(True, index=d)
    up.iloc[k:] = False  # Nifty leaves the up band but is not yet below the down band
    dn = pd.Series(False, index=d)
    r = gk.trades("GKBN", P, panel, S, L, up, B, dn).iloc[0]
    assert r.reason == "cross_down"  # inside the Nifty band: held
    dn.iloc[k + 5 :] = True
    r = gk.trades("GKBN", P, panel, S, L, up, B, dn).iloc[0]
    assert r.reason == "nifty_down" and r.exit_date == d[k + 6]
