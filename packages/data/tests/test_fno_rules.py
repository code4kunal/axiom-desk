from datetime import date, timedelta
from itertools import pairwise

import pytest
from axiom_data import fno_rules
from axiom_data.fno_rules import (
    RULE_CHANGES,
    expiry_weekday,
    has_weekly_expiry,
    lot_size,
    scheduled_monthly_expiry,
    split_periods,
)


@pytest.mark.parametrize(
    ("year", "month", "expected"),
    [
        (2019, 12, date(2019, 12, 26)),  # Thursday era
        (2025, 8, date(2025, 8, 28)),  # last Thursday before the switch
        (2025, 9, date(2025, 9, 30)),  # first Tuesday-era monthly
        (2026, 1, date(2026, 1, 27)),
    ],
)
def test_monthly_expiry(year: int, month: int, expected: date) -> None:
    got = scheduled_monthly_expiry(year, month)
    assert got == expected
    assert got.weekday() == expiry_weekday(got)


def test_expiry_weekday_switches_on_1_sep_2025() -> None:
    assert expiry_weekday(date(2025, 8, 31)) == 3
    assert expiry_weekday(date(2025, 9, 1)) == 1


def test_weekly_expiries_after_the_cut() -> None:
    before, after = date(2024, 11, 19), date(2024, 11, 20)
    assert has_weekly_expiry("BANKNIFTY", before) and not has_weekly_expiry("BANKNIFTY", after)
    assert has_weekly_expiry("NIFTY", before) and has_weekly_expiry("NIFTY", after)
    assert not has_weekly_expiry("RELIANCE", before)


def test_lot_size_refuses_to_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(KeyError):
        lot_size("NIFTY", date(2025, 1, 2))
    table = {"NIFTY": ((date(2021, 1, 1), 50, "a"), (date(2024, 11, 20), 75, "b"))}
    monkeypatch.setattr(fno_rules, "LOT_SIZES", table)
    assert lot_size("NIFTY", date(2024, 11, 19)) == 50
    assert lot_size("NIFTY", date(2024, 11, 20)) == 75
    with pytest.raises(KeyError):
        lot_size("NIFTY", date(2020, 12, 31))


def test_split_periods_cover_the_range_and_cut_at_every_change() -> None:
    start, end = date(2024, 1, 1), date(2025, 12, 31)
    periods = split_periods(start, end)
    assert periods[0][0] == start and periods[-1][1] == end
    for (_, a_end), (b_start, _) in pairwise(periods):
        assert b_start == a_end + timedelta(days=1)
    assert [p[0] for p in periods[1:]] == [c.effective for c in RULE_CHANGES]
    assert split_periods(date(2020, 1, 1), date(2020, 12, 31)) == [
        (date(2020, 1, 1), date(2020, 12, 31))
    ]


def test_split_period_ending_on_a_change_day() -> None:
    cut = RULE_CHANGES[0].effective
    assert split_periods(date(2024, 1, 1), cut) == [
        (date(2024, 1, 1), cut - timedelta(days=1)),
        (cut, cut),
    ]
