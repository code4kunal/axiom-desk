import json

import numpy as np
import pandas as pd
import swing


def bars(c, v=None, rng=0.01, o=None):
    c = np.asarray(c, float)
    o = c.copy() if o is None else np.asarray(o, float)
    a = {
        "o": o,
        "c": c,
        "h": np.maximum(o, c) * (1 + rng),
        "l": np.minimum(o, c) * (1 - rng),
        "v": np.full(len(c), 2e5) if v is None else np.asarray(v, float),
    }
    a["sma10"], a["sma20"] = swing.sma(c, 10), swing.sma(c, 20)
    a["adr20"] = swing.sma(a["h"] / a["l"] - 1, 20)
    return a


def test_run_exit_time_stop_trail_partial():
    op = np.array([10, 10, 10, 10, 10, 10.0])
    lo = np.array([9.5, 9.6, 9.6, 9.6, 9.6, 9.6])
    cl = np.array([10, 10.1, 10.2, 10.3, 10.4, 10.5])
    # time: hold 5 incl. entry bar 1 -> close of bar 5
    assert swing.run_exit(op, lo, cl, 1, 10, 9.0, 1, hold=5) == [(5, 10.5, 1.0, "time")]
    # stop: low touches stop on bar 2
    lo2 = lo.copy()
    lo2[2] = 8.9
    assert swing.run_exit(op, lo2, cl, 1, 10, 9.0, 1, hold=5) == [(2, 9.0, 1.0, "stop")]
    # gap through stop fills at the open
    op2 = op.copy()
    op2[3] = 8.0
    lo3 = lo.copy()
    lo3[3] = 7.9
    assert swing.run_exit(op2, lo3, cl, 1, 10, 9.0, 1, hold=5) == [(3, 8.0, 1.0, "stop")]
    # trail: first close below the line on bar 3 -> next open
    trail = np.array([0, 0, 0, 11, 0, 0.0])
    assert swing.run_exit(op, lo, cl, 1, 10, 9.0, 2, trail=trail) == [(4, 10.0, 1.0, "trail")]
    # partial at bar e+3, stop moves to entry, then stopped at breakeven
    lo4 = lo.copy()
    lo4[5] = 9.9
    legs = swing.run_exit(op, lo4, cl, 1, 10, 9.0, 2, half_at=3)
    assert legs == [(4, 10.4, 0.5, "partial"), (5, 10.0, 0.5, "stop")]


def test_sb4_and_sbmb():
    c = [100, 100, 100, 100, 99, 104]  # last bar +5.05%
    v = [2e5, 2e5, 2e5, 2e5, 1e5, 3e5]
    a = bars(c, v, o=[100, 100, 100, 100, 100, 100])
    assert swing.sb4(a)[-1]
    a_lowvol = bars(c, [2e5, 2e5, 2e5, 2e5, 4e5, 3e5])
    assert not swing.sb4(a_lowvol)[-1]  # v <= v1
    # sbmb: needs 20 bars for range average; quiet base then burst closing near high
    c2 = [100.0] * 24 + [99.0, 104.0]
    o2 = [100.0] * 24 + [100.0, 100.5]
    v2 = [2e5] * 25 + [3e5]
    a2 = bars(c2, v2, rng=0.0, o=o2)
    a2["h"][-1], a2["l"][-1] = 104.2, 100.0
    assert swing.sbmb(a2)[-1]
    a3 = bars(c2, v2, rng=0.0, o=o2)
    a3["h"][-1], a3["l"][-1] = 110.0, 100.0  # close in the bottom half of the range
    assert not swing.sbmb(a3)[-1]
    c4 = [100.0] * 21 + [101, 102, 103, 104.0, 108.2]  # up 3 days in a row before the burst
    a4 = bars(c4, v2, rng=0.0, o=[*c4[:-1], 104.0])
    a4["h"][-1], a4["l"][-1] = 108.3, 104.0
    a4["h"][:-2] += 3.0  # wide earlier bars, so bar t-1 counts as narrow: only up3 blocks
    assert swing.sb4(a4)[-1] and not swing.sbmb(a4)[-1]


def test_sbep_and_qmep():
    c = [100.0] * 140 + [111.0]
    v = [2e5] * 140 + [9e5]
    a = bars(c, v, o=[100.0] * 140 + [110.5])
    assert swing.sbep(a)[-1] and swing.qmep(a)[-1]
    a_red = bars(c, v, o=[100.0] * 140 + [112.0])  # gap held? no: red day
    assert not swing.qmep(a_red)[-1]
    c_run = [*np.linspace(60, 100, 140), 111.0]  # rallied 60% before the gap
    assert not swing.qmep(bars(c_run, v, o=[*c_run[:-1], 110.5]))[-1]
    a_thin = bars(c, [2e5] * 140 + [2.5e5], o=[100.0] * 140 + [110.5])
    assert not swing.sbep(a_thin)[-1]
    a_2x = bars(c, [2e5] * 140 + [5e5], o=[100.0] * 140 + [110.5])  # 2.5x avg, >= 300k
    assert not swing.sbep(a_2x)[-1]


def qm_base():
    up = list(np.linspace(50, 100, 21))  # +100% pole
    cons = [97, 95, 96, 97, 96, 97, 98, 97, 98, 99, 98, 99, 99, 98, 99]
    pre = list(np.linspace(40, 50, 260))[:-1]
    c = np.array(pre + up + cons, float)
    a = bars(c, rng=0.03)
    # tighten the last five bars
    for k in range(1, 6):
        a["h"][-k], a["l"][-k] = c[-k] * 1.004, c[-k] * 0.996
    a["adr20"] = np.full(len(c), 0.06)
    return a


def test_qmbo_setup():
    a = qm_base()
    t = len(a["c"])
    for f in ("o", "h", "l", "c", "v"):
        a[f] = np.append(a[f], a[f][-1])
    for f in ("sma10", "sma20", "adr20"):
        a[f] = np.append(a[f], a[f][-1])
    H = swing.qmbo_setup(a, t)
    assert H is not None and np.isclose(H, a["h"][t - 16])
    b = qm_base()
    b["adr20"] = np.full(len(b["c"]), 0.03)  # ADR below 5%
    for f in ("o", "h", "l", "c", "v", "sma10", "sma20", "adr20"):
        b[f] = np.append(b[f], b[f][-1])
    assert swing.qmbo_setup(b, t) is None


def jshot_bars(last_v):
    c = np.r_[np.full(240, 100.0), np.linspace(104, 135, 8), np.full(10, 134.0), [137.0]]
    a = bars(c, np.r_[np.full(len(c) - 1, 4e5), last_v], rng=0.04)
    a["h"][-6:-1], a["l"][-6:-1] = 134.0 * 1.005, 134.0 * 0.96  # 1-week range, volatile
    a["l"][-1] = 136.0
    return a


def test_jshot():
    assert swing.jshot(jshot_bars(9e5))[-1]
    assert not swing.jshot(jshot_bars(4e5))[-1]  # no RVOL
    flat = jshot_bars(9e5)
    flat["c"][-22] = 120.0  # screen bar t-1: 20-bar return only ~12%
    assert not swing.jshot(flat)[-1]


def test_mix_and_gate():
    tr = pd.DataFrame({"bucket": list("LLMMSSSSXX")})
    share, ok = swing.mix(tr)
    assert ok and share["S"] == 0.4
    assert not swing.mix(pd.DataFrame({"bucket": list("LLLLLLLLLM")}))[1]
    s = {
        "mean_ret_pct": 0.4,
        "win_rate_pct": 30,
        "cagr_pct": 25,
        "bench_cagr_pct": 12,
        "calmar": 1.8,
    }
    assert all(swing.gate(s, True).values())  # momentum gate: a 30% win rate can pass
    assert not swing.gate({**s, "mean_ret_pct": -0.1}, True)["mean_ret>0"]
    g = swing.gate({**s, "cagr_pct": np.float64(-5.0)}, np.True_)
    assert json.loads(json.dumps(g)) == {**g} and g["cagr>20"] is False
    assert not swing.gate({**s, "bench_cagr_pct": 13}, True)["cagr>=2x_nifty"]


def test_portfolio_partial_counts_one_position():
    d = pd.bdate_range("2020-01-01", periods=6)
    c = pd.DataFrame({"A": [100, 100, 104, 106, 108, 110.0]}, index=d)
    P = {"c": c}
    legs = [(d[3], 106.0, 0.5, "partial"), (d[5], 110.0, 0.5, "trail")]
    sig = pd.DataFrame(
        [
            {
                "ticker": "A",
                "entry_date": d[1],
                "exit_date": d[5],
                "entry": 100.0,
                "stop": 95.0,
                "legs": legs,
                "reason": "trail",
                "rs": 1.0,
                "bucket": "L",
            }
        ]
    )
    _eq, tr = swing.portfolio(P, sig, d[0], d[-1], sizing="risk", risk=0.005, cap=0.20)
    assert len(tr) == 1 and tr.pnl.iloc[0] > 0
    # risk sizing: 0.5% of 1 cr / Rs 5 risk = 10,000 sh -> Rs 10 lakh (under the 20% cap)
    assert tr.qty.iloc[0] == np.floor(1e6 / (100 * 1.001))


def test_portfolio_odd_qty_partial_closes_fully():
    d = pd.bdate_range("2020-01-01", periods=6)
    P = {"c": pd.DataFrame({"A": [101, 101, 104, 106, 108, 110.0]}, index=d)}
    legs = [(d[3], 106.0, 0.5, "partial"), (d[5], 110.0, 0.5, "trail")]
    row = {
        "ticker": "A",
        "entry_date": d[1],
        "exit_date": d[5],
        "entry": 101.0,
        "stop": 95.0,
        "legs": legs,
        "reason": "trail",
        "rs": 1.0,
        "bucket": "L",
    }
    _eq, tr = swing.portfolio(P, pd.DataFrame([row]), d[0], d[-1], sizing="risk")
    assert tr.qty.iloc[0] % 2 == 1  # odd share count: the half leg cannot split evenly
    assert len(tr) == 1  # position closed by its last leg, not left with one share


def test_qmbo_skips_zero_risk():
    a = qm_base()
    t = len(a["c"])
    H = a["h"][t - 16]
    for f in ("o", "h", "l", "c", "v", "sma10", "sma20", "adr20"):
        a[f] = np.append(a[f], a[f][-1])
    a["o"][t], a["h"][t], a["l"][t], a["c"][t] = H, H * 1.02, H, H * 1.01  # low == entry
    a["ok"], a["rs"] = np.ones(t + 1, bool), np.ones(t + 1)
    a["c"] = np.append(a["c"], H)
    for f in ("o", "h", "l", "v", "sma10", "sma20", "adr20", "rs"):
        a[f] = np.append(a[f], a[f][-1])
    a["ok"] = np.ones(t + 2, bool)
    assert all(p["entry"] > p["stop"] for p in swing.book_trades(a, "QMBO"))


def test_mix_ep_neglect_filter():
    c = [100.0] * 140 + [105.0]
    v = [2e5] * 140 + [9e5]
    assert swing.mix_ep(bars(c, v))[-1]
    c_run = [*np.linspace(60, 100, 140), 105.0]  # +60% before the surge: not neglected
    assert swing.sbep(bars(c_run, v))[-1] and not swing.mix_ep(bars(c_run, v))[-1]


def qmbob_day(close_frac):
    """qm_base plus day t: opens below the pivot, breaks out, dips below the ADR cap."""
    a = qm_base()
    t = len(a["c"])
    H = a["h"][t - 16]
    for f in ("o", "h", "l", "c", "v", "sma10", "sma20", "adr20"):
        a[f] = np.append(a[f], [a[f][-1]] * 3)
    cap = H * (1 - 0.06)
    a["o"][t], a["h"][t], a["l"][t], a["c"][t] = H * 0.99, H * 1.03, cap * 0.98, H * close_frac
    a["o"][t + 1 :], a["l"][t + 1 :], a["c"][t + 1 :] = H * 1.02, H * 1.01, H * 1.03
    a["ok"], a["rs"] = np.ones(t + 3, bool), np.ones(t + 3)
    return a, t, cap


def test_qmbob_best_order():
    a, t, cap = qmbob_day(1.02)
    worst = [p for p in swing.book_trades(a, "QMBO") if p["t"] == t]
    best = [p for p in swing.book_trades(a, "QMBOB") if p["t"] == t]
    assert worst[0]["legs"] == [(t, cap, 1.0, "stop")]  # parent: stopped on the entry day
    assert (
        np.isclose(best[0]["stop"], cap) and best[0]["legs"][0][0] > t
    )  # bound: stop at the cap, live from t+1
    a2, t2, cap2 = qmbob_day(0.90)  # closes below the cap: stopped after entry
    assert next(p for p in swing.book_trades(a2, "QMBOB") if p["t"] == t2)["legs"] == [
        (t2, cap2, 1.0, "stop")
    ]


def test_close_entry_books_buy_signal_day():
    c = [100.0] * 260 + [105.0, 106, 107, 108, 109, 110, 111]
    o = [100.0] * 260 + [101.0, 106, 107, 108, 109, 110, 111]
    v = [2e5] * 259 + [1e5, 3e5] + [2e5] * 6
    a = bars(c, v, o=o)
    a["ok"], a["rs"] = np.ones(len(c), bool), np.ones(len(c))
    late, now = swing.book_trades(a, "SB4")[0], swing.book_trades(a, "SB4C")[0]
    assert now["e"] == now["t"] == 260 and now["entry"] == 105.0
    assert late["e"] == 261 and late["entry"] == 106.0


def test_arrays_regime():
    d = pd.bdate_range("2019-01-01", periods=120)
    px = pd.DataFrame({"A": np.full(120, 50.0)}, index=d)
    bench = pd.Series(np.r_[np.linspace(100, 160, 80), np.linspace(160, 100, 40)], index=d)
    P = {f: px for f in ("o", "h", "l", "c", "v")}
    P.update(ok=px > 0, rs_rank=px, bench=bench)
    r = swing.arrays(P, "A")["regime"]
    assert not r[:59].any() and r[60:80].all() and not r[-5:].any()
    a = bars([100.0] * 140 + [105.0], [2e5] * 140 + [9e5])
    a["regime"] = np.ones(141, bool)
    assert swing.mixr(a)[-1]
    a["regime"][-1] = False
    assert swing.mix_ep(a)[-1] and not swing.mixr(a)[-1]


def pyr_bars():
    cl = np.r_[np.full(25, 100.0), np.linspace(101, 115, 10), [116.0, 117, 118, 119, 120]]
    return cl.copy(), cl * 1.01, cl * 0.99, cl


def test_run_pyr_partial_adds_trail():
    op, hi, lo, cl = pyr_bars()
    s20 = np.full(len(cl), 90.0)
    s20[36] = 200.0  # first close below SMA20 on bar 36
    legs = swing.run_pyr(op, hi, lo, cl, 25, 100.0, 95.0, np.zeros(len(cl)), s20)
    assert [(b, why) for b, _px, _f, why in legs] == [
        (27, "partial"),
        (28, "add"),
        (33, "add"),  # second add waits 5 sessions; a third is not allowed
        (37, "trail"),
    ]
    assert legs[0][1] == 105.0 and legs[0][2] == 1 / 3 and legs[1][2] == -0.5
    lo2 = lo.copy()
    lo2[26] = 94.0  # stop before +1R: whole unit out at the stop
    assert swing.run_pyr(op, hi, lo2, cl, 25, 100.0, 95.0, np.zeros(len(cl)), s20) == [
        (26, 95.0, 1.0, "stop")
    ]


def test_portfolio_pyramid_add_buys_more():
    d = pd.bdate_range("2020-01-01", periods=6)
    P = {"c": pd.DataFrame({"A": [100, 100, 102, 104, 107, 110.0]}, index=d)}
    row = {
        "ticker": "A",
        "entry_date": d[1],
        "exit_date": d[5],
        "entry": 100.0,
        "stop": 95.0,
        "rs": 1.0,
        "bucket": "L",
        "reason": "trail",
    }
    plain = [(d[5], 110.0, 1.0, "trail")]
    added = [(d[3], 104.0, -0.5, "add"), (d[5], 110.0, 1.0, "trail")]

    def run(legs, **kw):
        sig = pd.DataFrame([{**row, "legs": legs}])
        return swing.portfolio(P, sig, d[0], d[-1], sizing="risk", **kw)[1].pnl.iloc[0]

    assert run(added) > run(plain)  # the add bought 0.5x more shares and sold them at 110
    assert np.isclose(run(added, add_cap=0.0), run(plain))  # no room under the cap: no add


def test_run_pyr_limits_and_breakeven():
    n0 = np.zeros
    cl = np.r_[np.full(25, 100.0), np.linspace(101, 125, 18)]
    op, hi, lo = cl.copy(), cl * 1.01, cl * 0.99
    s20 = np.full(len(cl), 90.0)
    s20[41] = 500.0
    legs = swing.run_pyr(op, hi, lo, cl, 25, 100.0, 95.0, n0(len(cl)), s20)
    assert [why for *_x, why in legs].count("add") == 2  # long rally still stops at 2 adds
    # no new 20-session closing high after the partial: no add
    flat = np.r_[np.full(25, 100.0), [101.0, 102.0, 104.0], np.full(12, 103.5)]
    s20f = np.full(len(flat), 90.0)
    legs = swing.run_pyr(flat, flat * 1.01, flat * 0.99, flat, 25, 100.0, 95.0, n0(len(flat)), s20f)
    assert [why for *_x, why in legs] == ["partial", "add", "open_at_end"]
    # after the partial the stop sits at entry: a dip to 99 exits at breakeven
    be = np.r_[np.full(25, 100.0), [101.0, 104.5, 104.0, 103.0], np.full(5, 101.0)]
    lo_be = be * 0.99
    lo_be[29] = 99.0
    hi_be = be * 1.01
    legs = swing.run_pyr(
        be, hi_be, lo_be, be, 25, 100.0, 95.0, np.full(len(be), 1e9), s20f[: len(be)]
    )
    assert legs[-1] == (29, 100.0, 1.0, "stop")
    # add signalled, but the next open is below the stop: no add, stopped at the open
    gap = np.r_[np.full(25, 100.0), [101.0, 104.5, 99.0, 99.0]]
    legs = swing.run_pyr(
        gap, gap * 1.01, gap * 0.99, gap, 25, 100.0, 95.0, n0(len(gap)), s20f[: len(gap)]
    )
    assert [why for *_x, why in legs] == ["partial", "stop"] and legs[-1][1] == 99.0


def test_pyr_stop_capped_at_one_adr():
    c = [100.0] * 300 + [105.0, 106.0, 107.0, 108.0]  # book_trades starts at bar 252
    v = [2e5] * 300 + [9e5, 2e5, 2e5, 2e5]
    a = bars(c, v)
    a["l"][300] = 90.0  # wide signal day: low of day is far below 1 ADR
    a["regime"], a["ok"], a["rs"] = np.ones(len(c), bool), np.ones(len(c), bool), np.ones(len(c))
    p = next(x for x in swing.book_trades(a, "PYR") if x["t"] == 300)
    assert np.isclose(p["stop"], p["entry"] * (1 - a["adr20"][300])) and p["stop"] > 90.0


def test_run_exit_arm_switches_to_ema_trail():
    cl = np.array([100, 100, 103, 106, 108, 109, 110, 111, 104, 104.0])
    op, lo = cl.copy(), cl * 0.99
    ema = np.full(len(cl), 105.0)
    # parent: 5-session time stop exits at the close of bar 5
    assert swing.run_exit(op, lo, cl, 1, 100.0, 95.0, 2, hold=5) == [(5, 109.0, 1.0, "time")]
    # armed at bar 3 (close 106 >= 105): time stop off, exit at the open after the close below EMA20
    legs = swing.run_exit(op, lo, cl, 1, 100.0, 95.0, 2, hold=5, arm=0.05, arm_trail=ema)
    assert legs == [(9, 104.0, 1.0, "trail_ema")]
    # never reaches +5%: parent exit unchanged
    flat = np.array([100, 100, 101, 102, 103, 104, 104, 104, 104, 104.0])
    assert swing.run_exit(
        flat, flat * 0.99, flat, 1, 100.0, 95.0, 2, hold=5, arm=0.05, arm_trail=ema
    ) == [(5, 104.0, 1.0, "time")]
    # armed trade still respects the initial stop
    lo2 = lo.copy()
    lo2[6] = 94.0
    assert swing.run_exit(op, lo2, cl, 1, 100.0, 95.0, 2, hold=5, arm=0.05, arm_trail=ema)[-1] == (
        6,
        95.0,
        1.0,
        "stop",
    )
    # trail parent: the SMA trail is replaced by the EMA once armed
    sma_line = np.full(len(cl), 0.0)
    sma_line[6] = 200.0  # would fire on bar 6 if still active
    assert swing.run_exit(
        op, lo, cl, 1, 100.0, 95.0, 2, trail=sma_line, arm=0.05, arm_trail=ema
    ) == [(9, 104.0, 1.0, "trail_ema")]


def test_ema_and_arm_books_match_parents():
    x = np.array([10.0, 20.0, 30.0])
    k = 2 / 21
    assert np.allclose(swing.ema(x, 20), [10.0, 10 + k * 10, (10 + k * 10) * (1 - k) + k * 30])
    d = pd.bdate_range("2019-01-01", periods=30)
    px = pd.DataFrame({"A": np.r_[np.full(29, 50.0), 80.0]}, index=d)
    P = {f: px for f in ("o", "h", "l", "c", "v")}
    P.update(ok=px > 0, rs_rank=px, bench=px["A"])
    assert np.isclose(swing.arrays(P, "A")["ema20"][-1], 50 + 30 * k)
    armed = [b for b, spec in swing.BOOKS.items() if "arm" in spec[2]]
    gated = ["SB4CEKN", "SB4CEKS", "SBEPCEKN", "SBEPCEKS"]  # 18-21, see test_kalman_gates
    exits = ["SB4CEKNH", "SB4CEKNW", "SB4CEKNHW", "SBEPCEKNW"]  # 22-25, see test_exit_variant_books
    reform = [b for b in swing.BOOKS if b.startswith("R")]  # 26-39, see test_reformed_books
    assert sorted(armed) == sorted(["MIXRE", "SB4CE", "SBEPCE", "SBMBCE", *gated, *exits, *reform])
    for b in (b for b in armed if b not in gated + exits + reform):
        rule, entry, ex, size = swing.BOOKS[b]
        prule, pentry, pex, psize = swing.BOOKS[b[:-1]]
        assert (rule, entry, size) == (prule, pentry, psize)
        assert ex == {**pex, "arm": 0.05, "arm_trail": "ema20"}


def test_kalman_matches_pine():
    x = np.array([10.0, 20.0, 30.0])
    k = swing.kalman(x, 50)
    p1 = (1 - 1 / 1.5) * 1 + 0.1 / 50  # bar 0 updates P although the estimate is still na
    g1 = p1 / (p1 + 0.5)
    e1 = 10 + g1 * 10
    p2 = (1 - g1) * p1 + 0.002
    g2 = p2 / (p2 + 0.5)
    assert np.isnan(k[0]) and np.allclose(k[1:], [e1, e1 + g2 * (30 - e1)])
    # P converges whatever the data: a fixed-gain EMA, gain about 0.061 (L=50) and 0.021 (L=150)
    for n, g in ((50, 0.0613), (150, 0.0209)):
        y = swing.kalman(np.r_[np.zeros(2000), 1.0], n)
        assert abs(y[-1] - g) < 1e-3
    up = swing.kal_up(np.r_[np.linspace(100, 200, 400), np.linspace(200, 100, 400)])
    assert up[300] and not up[-1] and not up[0]


def test_kalman_gates():
    d = pd.bdate_range("2015-01-01", periods=700)
    bench = pd.Series(np.r_[np.linspace(100, 200, 400), np.linspace(200, 100, 300)], index=d)
    px = pd.DataFrame({"A": np.full(700, 50.0)}, index=d)
    close = pd.DataFrame({"A": bench.to_numpy()[::-1].copy()}, index=d)  # up 300, down 400
    P = {f: px for f in ("o", "h", "l", "v")}
    P.update(c=close, ok=px > 0, rs_rank=px, bench=bench.iloc[10:])  # bench starts 10 bars late
    ar = swing.arrays(P, "A")
    kn, ks = ar["kn"], ar["ks"]
    assert np.array_equal(kn[10:], swing.kal_up(bench.to_numpy()[10:])) and not kn[:10].any()
    assert kn[350] and not kn[-1]
    assert np.array_equal(ks, swing.kal_up(close["A"].to_numpy())) and ks[250] and not ks[-1]
    c = [100.0] * 260 + [105.0, 106, 107, 108, 109, 110, 111]
    v = [2e5] * 259 + [1e5, 3e5] + [2e5] * 6
    a = bars(c, v)
    a["ok"], a["rs"] = np.ones(len(c), bool), np.ones(len(c))
    a["ema20"] = swing.ema(a["c"], 20)
    a["kn"], a["ks"] = np.ones(len(c), bool), np.ones(len(c), bool)
    base = swing.book_trades(a, "SB4CE")
    assert base and swing.book_trades(a, "SB4CEKN") == base == swing.book_trades(a, "SB4CEKS")
    a["kn"][260] = False
    assert swing.book_trades(a, "SB4CEKN") == [] and swing.book_trades(a, "SB4CEKS") == base
    a["kn"][260], a["ks"][260] = True, False
    assert swing.book_trades(a, "SB4CEKS") == [] and swing.book_trades(a, "SB4CEKN") == base
    for b in ("SB4CEKN", "SB4CEKS", "SBEPCEKN", "SBEPCEKS"):
        assert swing.BOOKS[b][1:] == swing.BOOKS[b[:-2]][1:]


def test_kalman_cache_follows_the_panel():
    d = pd.bdate_range("2015-01-01", periods=400)
    px = pd.DataFrame({"A": np.full(400, 50.0)}, index=d)
    up, down = (pd.Series(np.linspace(100, 200, 400)[::k], index=d) for k in (1, -1))
    for bench, want in ((up, True), (down, False), (up, True)):
        P = {f: px for f in ("o", "h", "l", "c", "v")}
        P.update(ok=px > 0, rs_rank=px, bench=bench.copy())  # fresh object, as in each live job
        assert swing.arrays(P, "A")["kn"][-1] == want


def test_run_exit_wide_trail_after_twenty_percent():
    cl = np.array([100, 100, 106, 112, 121, 118, 116, 114, 112, 110.0])
    op, lo = cl.copy(), cl * 0.99
    ema = np.array([0, 0, 100, 105, 110, 117, 117, 117, 117, 117.0])  # first close below: bar 6
    sma50 = np.full(len(cl), 111.0)
    kw = dict(hold=5, arm=0.05, arm_trail=ema)
    assert swing.run_exit(op, lo, cl, 1, 100.0, 95.0, 2, **kw) == [(7, 114.0, 1.0, "trail_ema")]
    legs = swing.run_exit(op, lo, cl, 1, 100.0, 95.0, 2, **kw, wide=0.20, wide_trail=sma50)
    assert legs == [(9, 110.0, 1.0, "open_at_end")]  # 110 < 111 on the last bar: no next open
    cl2 = np.r_[cl, 109.0]
    legs = swing.run_exit(
        cl2.copy(),
        cl2 * 0.99,
        cl2,
        1,
        100.0,
        95.0,
        2,
        hold=5,
        arm=0.05,
        arm_trail=np.r_[ema, 117.0],
        wide=0.20,
        wide_trail=np.full(11, 111.0),
    )
    assert legs == [(10, 109.0, 1.0, "trail_wide")]
    # peak +19%: never widens, EMA20 exit as before
    low = np.array([100, 100, 106, 112, 119, 118, 116, 114, 112, 110.0])
    assert swing.run_exit(
        low.copy(), low * 0.99, low, 1, 100.0, 95.0, 2, **kw, wide=0.20, wide_trail=sma50
    ) == [(7, 114.0, 1.0, "trail_ema")]


def test_exit_variant_books():
    for name, parent, extra in (
        ("SB4CEKNH", "SB4CEKN", dict(hold=20)),
        ("SB4CEKNW", "SB4CEKN", dict(wide=0.20, wide_trail="sma50")),
        ("SB4CEKNHW", "SB4CEKN", dict(hold=20, wide=0.20, wide_trail="sma50")),
        ("SBEPCEKNW", "SBEPCEKN", dict(wide=0.20, wide_trail="sma50")),
    ):
        r, e, x, sz = swing.BOOKS[name]
        pr, pe, px_, ps = swing.BOOKS[parent]
        assert (r, e, sz) == (pr, pe, ps) and x == {**px_, **extra}
    c = np.arange(1.0, 61.0)
    d = pd.bdate_range("2019-01-01", periods=60)
    px = pd.DataFrame({"A": c}, index=d)
    P = {f: px for f in ("o", "h", "l", "c", "v")}
    P.update(ok=px > 0, rs_rank=px, bench=px["A"])
    assert np.isnan(swing.arrays(P, "A")["sma50"][48]) and swing.arrays(P, "A")["sma50"][-1] == 35.5


def test_reformed_books():
    arm = dict(arm=0.05, arm_trail="ema20")
    want = {
        "RSB4KN": ("SB4C", True),
        "RSBMBKN": ("SBMBC", True),
        "RSBEPKN": ("SBEPC", True),
        "RQMBO": ("QMBOB", False),
        "RQMBOKN": ("QMBOB", True),
        "RQMEP": ("QMEP", False),
        "RQMEPKN": ("QMEP", True),
        "RJSHOT": ("JSHOT", False),
        "RJSHOTKN": ("JSHOT", True),
        "RMIX": ("MIX", False),
        "RMIXKN": ("MIX", True),
    }
    assert sorted(b for b in swing.BOOKS if b.startswith("R")) == sorted(want)
    for b, (parent, kn) in want.items():
        r, e, x, sz = swing.BOOKS[b]
        pr, pe, px_, ps = swing.BOOKS[parent]
        assert (r, e, sz) == (pr, pe, ps)
        assert x == {**px_, **arm, **({"gate": "kn"} if kn else {})}


def test_gate_in_exit_spec_blocks_entries_qmbo_too():
    a, t, _cap = qmbob_day(1.02)
    a["ema20"] = swing.ema(a["c"], 20)
    a["kn"] = np.ones(len(a["c"]), bool)
    base = [p["t"] for p in swing.book_trades(a, "RQMBO")]
    assert t in base and [p["t"] for p in swing.book_trades(a, "RQMBOKN")] == base
    a["kn"][t] = False
    assert t not in [p["t"] for p in swing.book_trades(a, "RQMBOKN")]
    # the best-order branch still applies to the reformed QMBO book
    best = next(p for p in swing.book_trades(a, "RQMBO") if p["t"] == t)
    assert best["legs"][0][0] > t
    c = [100.0] * 260 + [105.0, 106, 107, 108, 109, 110, 111]
    v = [2e5] * 259 + [1e5, 3e5] + [2e5] * 6
    b = bars(c, v)
    b["ok"], b["rs"] = np.ones(len(c), bool), np.ones(len(c))
    b["ema20"], b["kn"] = swing.ema(b["c"], 20), np.ones(len(c), bool)
    assert swing.book_trades(b, "RSB4KN") == swing.book_trades(b, "SB4CEKN") != []
    b["kn"][260] = False
    assert swing.book_trades(b, "RSB4KN") == [] == swing.book_trades(b, "SB4CEKN")


def test_new_cap_covers_every_jshot_book():
    assert [swing.new_cap(b) for b in swing.BOOKS if "JSHOT" in b] == [3, 3, 3]
    assert swing.new_cap("SB4CE") is None
