import garp
import pandas as pd
import pytest


@pytest.fixture
def years() -> pd.DataFrame:
    raw = pd.DataFrame({
        "symbol": "X", "fy_end": ["2023-03-31", "2024-03-31", "2025-03-31"],
        "revenue": [100.0, 130.0, 140.0], "ni": [10.0, 13.0, 13.5],
        "shares": [10.0, 10.0, 10.0], "equity": [50.0, 60.0, 80.0]})  # fmt: skip
    return garp.yearly(raw)


def rows(close: float, *dates: str) -> pd.DataFrame:
    return pd.DataFrame({"symbol": "X", "close": close, "signal": list(dates)})


def test_a_fiscal_year_counts_only_60_days_after_it_ends(years: pd.DataFrame) -> None:
    j = garp.as_of(rows(200.0, "2024-05-29", "2024-05-30", "2025-05-30"), years)
    # the day before FY24 is public the latest year is FY23, whose growth is unknown
    assert j.loc[0, "fy_end"] == "2023-03-31" and not j.loc[0, "has_fund"] and not j.loc[0, "garp"]
    assert j.loc[1, "fy_end"] == "2024-03-31"
    assert j.loc[1, "ni_g"] == pytest.approx(0.30) and j.loc[1, "rev_g"] == pytest.approx(0.30)
    assert j.loc[2, "fy_end"] == "2025-03-31"


def test_rows_keep_their_input_order(years: pd.DataFrame) -> None:
    j = garp.as_of(rows(200.0, "2025-05-30", "2024-05-29"), years)
    assert list(j["signal"]) == ["2025-05-30", "2024-05-29"]


def test_garp_needs_growth_a_fair_peg_and_size(years: pd.DataFrame) -> None:
    # FY24: net income +30%, revenue +30%, ROE 13/60 = 22%, EPS 13/10 = 1.3
    ok = garp.as_of(rows(26.0, "2024-05-30"), years)  # P/E 20, PEG 20/30 = 0.67
    assert ok.loc[0, "peg"] == pytest.approx(20 / 30)
    assert not ok.loc[0, "garp"]  # market cap 26 x 10 shares: far under INR 1,000 crore
    big = years.assign(shares_now=1e9, ni=years["ni"] * 1e8)  # same EPS 1.3, ROE 1e8x is fine
    assert garp.as_of(rows(26.0, "2024-05-30"), big).loc[0, "garp"]  # mcap 2.6e10
    assert not garp.as_of(rows(104.0, "2024-05-30"), big).loc[0, "garp"]  # P/E 80, PEG 2.7
    slow = big.assign(rev_g=0.10)
    assert not garp.as_of(rows(26.0, "2024-05-30"), slow).loc[0, "garp"]  # revenue +10%


def test_growth_across_a_missing_year_is_unknown() -> None:
    raw = pd.DataFrame({
        "symbol": "X", "fy_end": ["2022-03-31", "2023-03-31", "2024-03-31"],
        "revenue": [100.0, float("nan"), 140.0], "ni": [10.0, 11.0, 14.0],
        "shares": 10.0, "equity": 50.0})  # fmt: skip
    y = garp.yearly(raw)  # FY23 has no revenue: FY24 vs FY22 is two years, not YoY
    assert y.loc[y["fy_end"] == "2024-03-31", "rev_g"].isna().all()
