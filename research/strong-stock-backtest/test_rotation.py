"""Rotation checks (pure logic, no network)."""

import numpy as np
import pandas as pd
import pytest
from rotation import momentum_score


def test_momentum_score_is_causal_and_ranks_steady_winner_first():
    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2018-01-01", periods=400)
    r = rng.normal(0, 0.01, (400, 4))
    r[:, 0] += 0.002  # steady drift up: best return per unit of volatility
    c = pd.DataFrame(100 * np.exp(np.cumsum(r, axis=0)), idx, list("ABCD"))
    full, cut = momentum_score(c), momentum_score(c.iloc[:330])
    pd.testing.assert_frame_equal(full.iloc[:330], cut)
    assert full.iloc[-1].idxmax() == "A"


def test_frozen_quote_does_not_blank_the_cross_section():
    idx = pd.bdate_range("2018-01-01", periods=300)
    rng = np.random.default_rng(1)
    walk = np.cumsum(rng.normal(0, 0.01, (300, 3)), axis=0)
    c = pd.DataFrame(100 * np.exp(walk), idx, list("ABC"))
    # 40, a data gap, then a flat 50 for 238 sessions: zero vol but a non-zero 12-month return
    c["C"] = np.r_[np.full(48, 40.0), np.full(13, np.nan), np.full(239, 50.0)]
    last = momentum_score(c).iloc[-1]
    assert last[["A", "B"]].notna().all() and np.isnan(last["C"])


def test_membership_gates_the_signal_day_not_the_lookback():
    idx = pd.bdate_range("2018-01-01", periods=300)
    walk = np.cumsum(np.random.default_rng(2).normal(0, 0.01, (300, 3)), axis=0)
    c = pd.DataFrame(100 * np.exp(walk), idx, list("ABC"))
    elig = pd.DataFrame(True, idx, list("ABC"))
    elig.iloc[:-5, 0] = False  # A joined the universe 5 sessions ago
    elig.iloc[-1, 1] = False  # B left it today
    last = momentum_score(c, elig).iloc[-1]
    assert np.isfinite(last["A"]) and np.isnan(last["B"])


def test_sleeve_weights_split_add_and_leave_empty_sleeves_in_cash():
    from rotation import sleeve_weights

    a = pd.Series({"X": 3.0, "Y": 2.0, "Z": 1.0})
    b = pd.Series({"Y": 5.0, "W": 4.0})
    empty = pd.Series({"Q": np.nan})
    w = sleeve_weights([a, b, empty], [0.5, 0.3, 0.2], [2, 2, 2])
    assert w == {"X": 0.25, "Y": 0.25 + 0.15, "W": 0.15}  # 20% of empty sleeve stays in cash


def test_rotation_sells_before_buying_so_switch_stays_invested():
    from rotation import backtest

    idx = pd.bdate_range("2018-01-01", periods=320)
    walk = np.cumsum(np.random.default_rng(4).normal(0.001, 0.01, (320, 3)), axis=0)
    walk[:, 2] -= np.linspace(0, 1.5, 320)  # C trends down, so it never ranks first
    c = pd.DataFrame(100 * np.exp(walk), idx, ["A", "B", "C"])
    elig = pd.DataFrame(True, idx, ["A", "B", "C"])  # z-scores need two or more names
    switch = idx[idx >= "2019-03-01"][0]
    elig.loc[: idx[idx.get_loc(switch) - 2], "B"] = False  # month 1: only A; month 2: only B
    elig.loc[idx[idx.get_loc(switch) - 1] :, "A"] = False
    P = {"c": c, "o": c, "regime": pd.Series(True, idx)}
    eq, _ = backtest(P, [(elig, 1.0, 1)], pd.Timestamp("2019-02-01"), idx[-1])
    # after the switch the book must be nearly all B: slope of equity on B returns ~ 1, not ~ 0
    after = eq.loc[switch:].pct_change().dropna()
    slope = np.polyfit(c["B"].loc[switch:].pct_change().dropna(), after, 1)[0]
    assert slope > 0.95


def test_defensive_weights_top_positive_and_liquid_remainder():
    from rotation import defensive_weights

    m = pd.Series({"gilt": 0.03, "gold": 0.10, "silver": -0.05, "nasdaq100": 0.07,
                   "sp500": -0.01, "hangseng": np.nan, "liquid": 0.5})  # fmt: skip
    assert defensive_weights(m) == {"gold": 1 / 3, "nasdaq100": 1 / 3, "gilt": 1 / 3}
    m[["gilt", "nasdaq100"]] = -0.02
    w = defensive_weights(m)
    assert w.keys() == {"gold", "liquid"} and w["liquid"] == pytest.approx(2 / 3)  # remainder


def test_despike_removes_split_artefact_but_keeps_real_moves():
    from fetch_assets import despike

    s = pd.DataFrame({"x": [33.5, 33.6, 0.34, 0.34, 33.65, 33.75, 34.0, 13.0, 12.5, 12.0, 11.5]})
    out = despike(s)["x"].tolist()
    assert out[2] == out[3] == 33.6  # carried forward over the glitch
    assert out[7:] == [13.0, 12.5, 12.0, 11.5]  # a real -62% gap that stays is kept


def test_stop_sells_at_next_open_and_parks_cash():
    from rotation import backtest

    d = pd.bdate_range("2021-01-01", periods=40)  # Feb 1 rebalance at d[21], none after
    c = pd.DataFrame({"A": 100.0}, index=d)
    c.iloc[30:, 0] = 80.0  # gap down on session 30
    o = c.copy()
    o.iloc[31, 0] = 70.0  # next open is lower still
    stop = pd.DataFrame(False, index=d, columns=["A"])
    stop.iloc[30, 0] = True
    P = {"c": c, "o": o, "regime": pd.Series(True, d)}
    eq, per = backtest(P, [], d[1], d[-1], targets=lambda sd: {"A": 1.0}, stop=stop)
    jan_hold = eq.loc[: d[29]]
    assert eq.iloc[-1] == pytest.approx(eq.loc[d[31]])  # flat after the exit: cash, no re-entry
    assert per[-1] == pytest.approx(70.0 / 100.0 - 1)  # filled at the next open, not the close
    assert eq.loc[d[31]] < jan_hold.iloc[-1] * 0.71


def test_chain_splices_on_returns_and_keeps_old_when_new_never_listed():
    from fetch_assets import chain

    d = pd.bdate_range("2020-01-01", periods=4)
    old = pd.Series([100.0, 110.0, 121.0, 133.1], d)
    new = pd.Series([np.nan, np.nan, 10.0, 12.0], d)
    assert chain(old, new).tolist() == pytest.approx([100.0, 110.0, 121.0, 145.2])
    assert chain(old, new * np.nan).equals(old)  # early era: ETF not listed yet
