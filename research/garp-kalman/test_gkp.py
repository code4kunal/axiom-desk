"""Synthetic one-stock checks of the GKP-D event loop: next-open fill, TP1 partial, gap stop."""

import numpy as np
import pandas as pd
import pytest
from gkp import SLIP, run_len, simulate

T = "X.NS"


def frame(dates, val):
    return pd.DataFrame({T: val}, index=dates)


def setup():
    d = pd.bdate_range("2021-01-01", periods=10)
    o = np.full(10, 101.0)
    h = np.full(10, 102.0)
    lo = np.full(10, 100.5)
    c = np.full(10, 101.0)
    o[2], c[1], lo[1] = 100.0, 100.0, 99.0  # day 1: touch e20 (99.5) and reclaim; fill day 2
    h[4] = 104.0  # day 4: TP1 (1.5R) touched
    o[6], lo[6], h[6] = 95.0, 94.0, 96.0  # day 6: gap below the break-even stop
    P = dict(
        c=frame(d, c),
        o=frame(d, o),
        h=frame(d, h),
        l=frame(d, lo),
        v=frame(d, 2.0),
        ok=frame(d, True),
        tv20=frame(d, 1e12),
        sectors={},
    )
    X = dict(
        kf=frame(d, 99.5),
        ks=frame(d, 90.0),
        e20=frame(d, 99.5),
        vavg=frame(d, 1.0),
        perm=frame(d, True),
        plow=frame(d, 98.0),
        swing=frame(d, np.nan),
        atr=frame(d, 1.0),
        sec_neg10=frame(d, False),
        below50_2=frame(d, False),
    )
    pas = frame(d[:1], True)
    scores = {d[0]: pd.Series({T: 1.0})}
    gate = dict.fromkeys(d, True)
    return P, X, pas, scores, gate, d


def test_entry_tp1_and_gap_stop():
    P, X, pas, scores, gate, d = setup()
    _eq, tr, fl = simulate(P, X, pas, scores, gate, d[0], d[-1], lambda side, v: 0.0)
    first = fl.iloc[:3]
    px = 100.0 * (1 + SLIP)
    R = px - (98.0 - 0.25)
    q = int(70_000 / px)  # 7% stock cap binds before 0.75% risk
    assert list(first.why) == ["entry", "tp1", "stop"]
    assert first.date.tolist() == [d[2], d[4], d[6]]
    assert first.qty.tolist() == [q, round(0.4 * q), q - round(0.4 * q)]
    assert first.px.iloc[1] == pytest.approx(px + 1.5 * R)
    assert first.px.iloc[2] == 95.0  # gap: next executable price, not the stop
    assert tr.iloc[0].stop == pytest.approx(px)  # break-even after TP1


def test_run_len():
    b = pd.DataFrame({"a": [True, True, False, True]})
    assert run_len(b)["a"].tolist() == [1, 2, 0, 1]
