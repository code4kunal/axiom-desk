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
    s = {"win_rate_pct": 81, "cagr_pct": 25, "bench_cagr_pct": 12, "calmar": 1.8}
    assert all(swing.gate(s, True).values())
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
