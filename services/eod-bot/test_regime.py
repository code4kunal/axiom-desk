import nse_eod
import numpy as np
import pandas as pd
import pytest
import regime

DATES = pd.bdate_range("2026-01-01", periods=120).date.astype(str)


def index(trend: float = 1.0, n: int = 120, vol: float = 1000.0) -> pd.DataFrame:
    c = 100 * np.cumprod(np.full(n, trend))
    return pd.DataFrame(
        {
            "date": DATES[:n],
            "open": c,
            "high": c * 1.005,
            "low": c * 0.995,
            "close": c,
            "volume": vol,
        }
    )


def stocks(drift: float | list[float], n: int = 120, k: int = 10) -> pd.DataFrame:
    """k stocks; drift is daily multiplier (or list per stock)."""
    drifts: list[float] = drift if isinstance(drift, list) else [drift] * k
    return pd.DataFrame(
        {f"S{i}": 100 * np.cumprod(np.full(n, d)) for i, d in enumerate(drifts)},
        index=DATES[:n],
    )


def test_breadth_counts_4pct_days_and_ma() -> None:
    close = stocks(1.0, k=4)
    close.iloc[-1] = [105, 104, 100, 95]  # two +4%, one -5%
    b = regime.breadth(close).iloc[-1]
    assert (b["up4"], b["dn4"]) == (2, 1)
    assert b["t2108"] == 50  # two of four above their 40-day mean


def test_distribution_day_needs_drop_and_higher_volume() -> None:
    ix = index(1.0)
    ix.loc[118:, "volume"] = [900, 1100]
    ix.loc[119, "close"] = ix["close"].loc[118] * 0.997  # -0.3% on higher volume
    assert regime.distribution_days(ix).iloc[-1] == 1
    ix.loc[119, "volume"] = 800  # same drop, lighter volume
    assert regime.distribution_days(ix).iloc[-1] == 0


def test_bull_market_presses_and_bear_goes_cash() -> None:
    vix = pd.DataFrame({"close": [15.0] * 120})
    up = stocks(1.004)
    up.iloc[-3:, :3] *= [1.05, 1.0, 1.0]  # a few +4% days: positive 10-day breadth ratio
    bull = regime.assess(index(1.003), regime.breadth(up), vix)
    assert bull["score"] == 6 and bull["exposure"] == 1.0 and not bull["hedge"]
    bear_ix = index(0.997)
    bear_ix["volume"] = (
        np.arange(120) * 10.0 + 1000
    )  # every down day on rising volume = distribution
    bear = regime.assess(bear_ix, regime.breadth(stocks(0.996)), vix)
    assert bear["score"] == 0 and bear["exposure"] == 0.0 and bear["hedge"]


@pytest.mark.parametrize(
    "score,exp", [(6, 1.0), (5, 0.6), (4, 0.6), (3, 0.25), (2, 0.25), (1, 0.0), (0, 0.0)]
)
def test_exposure_ladder(score: int, exp: float) -> None:
    assert regime.ladder(score)[0] == exp


def test_sector_quadrants() -> None:
    rows: list[pd.DataFrame] = []
    for name, d in [("Nifty 50", 1.001), ("Nifty Bank", 1.003), ("Nifty IT", 0.998)]:
        ix = index(d).assign(name=name, pe=20.0, pb=3.0)
        rows.append(ix)
    sec = regime.sectors(pd.concat(rows)).set_index("sector")
    assert sec.loc["Bank", "quadrant"] == "LEADING" and sec.loc["IT", "quadrant"] == "LAGGING"
    assert sec["rs_1m"].loc["Bank"] > 0 > sec["rs_1m"].loc["IT"]


def test_parse_indices_real_header() -> None:
    text = (
        "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
        "Closing Index Value,"
        "Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
        "Nifty 50,27-11-2026,25839.25,25909.15,25565.9,25607.2,-277.3,-1.07,316493318,"
        "29895.58,20.86,3.14,1.33\n"
        "India VIX,27-11-2026,16.835,16.8625,15.1675,16.55,-0.29,-1.72,-,-,-,-,-\n"
    )
    df = nse_eod.parse_indices(text)
    n = df[df["name"] == "Nifty 50"].iloc[0]
    assert (n["date"], n["close"], n["pe"]) == ("2026-11-27", 25607.2, 20.86)
    assert df[df["name"] == "India VIX"]["volume"].isna().all()


def test_weakening_and_improving_quadrants() -> None:
    """Strong 3 months then a weak month -> WEAKENING; the mirror -> IMPROVING."""

    def turn(first: float, last: float) -> pd.DataFrame:
        ix = index(1.0)
        c = 100 * np.cumprod([first] * 99 + [last] * 21)
        ix[["open", "high", "low", "close"]] = np.c_[c, c * 1.005, c * 0.995, c]
        return ix

    frames = [index(1.0).assign(name="Nifty 50"), turn(1.006, 0.998).assign(name="Nifty Metal"),
              turn(0.994, 1.003).assign(name="Nifty Pharma")]  # fmt: skip
    sec = regime.sectors(pd.concat(frames).assign(pe=20.0, pb=3.0)).set_index("sector")
    assert sec.loc["Metal", "quadrant"] == "WEAKENING"
    assert sec.loc["Pharma", "quadrant"] == "IMPROVING"


def test_tag_setups_maps_industry_to_sector_quadrant() -> None:
    sec = pd.DataFrame(
        {"sector": ["Capital Goods", "Realty"], "quadrant": ["LAGGING", "IMPROVING"]}
    )
    rows = [{"symbol": "PTCIL", "screener": "tight_flag"}, {"symbol": "PRESTIGE", "screener": "x"},
            {"symbol": "RAMKY", "screener": "qm_breakout"}]  # fmt: skip
    t = regime.tag_setups(rows, {"PTCIL": "Capital Goods", "PRESTIGE": "Realty"}, sec).set_index(
        "symbol"
    )
    assert t.loc["PTCIL", "quadrant"] == "LAGGING" and t.loc["PRESTIGE", "quadrant"] == "IMPROVING"
    assert t.loc["RAMKY", "industry"] == "Unclassified" and t.loc["RAMKY", "quadrant"] == "n/a"
