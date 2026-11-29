from datetime import date, datetime

import pytest
from axiom_chartmath.bars import IST
from axiom_data.nse_calendar import calendar_for, is_trading_day, previous_trading_day


def test_holiday_and_weekend_are_not_trading_days() -> None:
    assert not is_trading_day(date(2026, 1, 26))  # Monday holiday
    assert not is_trading_day(date(2026, 1, 24))  # Saturday
    assert is_trading_day(date(2026, 1, 27))


def test_previous_trading_day_skips_holiday_and_weekend() -> None:
    # Tue 27 Jan -> Mon 26 Jan is a holiday, weekend before it -> Fri 23 Jan
    assert previous_trading_day(date(2026, 1, 27)) == date(2026, 1, 23)
    assert previous_trading_day(date(2026, 1, 28)) == date(2026, 1, 27)


def test_last_five_minute_bar_is_1525_to_1530() -> None:
    cal = calendar_for(2026)
    assert cal.session_date(datetime(2026, 1, 27, 15, 25, tzinfo=IST)) == date(2026, 1, 27)
    assert cal.session_date(datetime(2026, 1, 27, 15, 30, tzinfo=IST)) is None


def test_year_without_list_raises_naming_it() -> None:
    with pytest.raises(ValueError, match="NSE 2027 holiday list not entered"):
        is_trading_day(date(2027, 1, 4))
    with pytest.raises(ValueError, match="NSE 2027 holiday list not entered"):
        previous_trading_day(date(2027, 1, 4))


def test_previous_trading_day_across_year_boundary_needs_prior_list() -> None:
    with pytest.raises(ValueError, match="NSE 2025 holiday list not entered"):
        previous_trading_day(date(2026, 1, 1))
