import basket
import pandas as pd
import pytest
from test_garp import NP, grower

ASOF = pd.Timestamp("2021-07-01")
ASSETS = pd.Series({k: 100.0 for k in basket.ref.TREND})
ASMA = pd.Series({k: 90.0 for k in basket.ref.TREND})


def test_build_equal_weights_liquid_passers_and_half_split():
    fund = {"A.NS": grower(), "B.NS": grower(), "C.NS": grower()}
    px = 30 * NP[6] / 10  # PEG 1.2, mcap 11k cr: passes (see test_garp)
    close = pd.Series({"A.NS": px, "B.NS": px, "C.NS": px})
    ok = pd.Series({"A.NS": True, "B.NS": True, "C.NS": False})
    g, half, screen = basket.build(ASOF, fund, close, ok, ASSETS, ASMA)
    assert g == {"A.NS": 0.5, "B.NS": 0.5}
    assert set(screen.ticker) == {"A.NS", "B.NS"}  # illiquid C never screened
    assert half["A.NS"] == pytest.approx(0.25)
    assert sum(half[k] for k in basket.ref.TREND) == pytest.approx(0.5)
    assert sum(half.values()) == pytest.approx(1.0)


def test_build_asset_below_sma_goes_liquid():
    low = ASMA.copy()
    low["gold"] = 200.0
    _, half, _ = basket.build(ASOF, {}, pd.Series(dtype=float), pd.Series(dtype=bool), ASSETS, low)
    assert "gold" not in half
    assert half["liquid"] == pytest.approx(0.5 / 6)


def test_period_return_weights_and_missing_flat():
    b = pd.DataFrame({"name": ["X", "Y"], "weight": [0.5, 0.5], "price": [100.0, 50.0]})
    ret, missing = basket.period_return(b, {"X": 110.0})
    assert ret == pytest.approx(0.05)
    assert missing == ["Y"]


def test_sessions_drops_hole_and_intraday_bar():
    idx = pd.bdate_range("2026-11-16", periods=3)  # Mon..Wed
    close = pd.DataFrame({"A": [1, None, 1], "B": [1, None, 1], "C": [1, 1, 1]}, index=idx)
    ist = "Asia/Kolkata"
    assert list(basket.sessions(close, pd.Timestamp("2026-11-18 20:00", tz=ist))) == [
        idx[0],
        idx[2],
    ]
    assert list(basket.sessions(close, pd.Timestamp("2026-11-18 11:00", tz=ist))) == [idx[0]]
