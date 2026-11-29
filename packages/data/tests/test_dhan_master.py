"""Hand-built rows in the compact scrip-master layout; no download."""

from datetime import date
from pathlib import Path

import pytest
from axiom_data.vendors.dhan_master import near_next_future, parse_scrip_master

SAMPLE = Path(__file__).parent / "fixtures" / "scrip_master_sample.csv"


def test_keeps_only_configured_nse_index_derivatives() -> None:
    book = parse_scrip_master(SAMPLE, ("NIFTY",))
    assert sorted(book) == [35001, 35002, 35003, 41001, 41002, 41003]
    assert all(c.underlying == "NIFTY" and c.lot_size == 65 for c in book.values())
    assert 51001 not in parse_scrip_master(SAMPLE, ("NIFTY",))
    assert 51001 in parse_scrip_master(SAMPLE, ("NIFTY", "BANKNIFTY"))


def test_weeklies_with_the_same_symbol_stay_two_contracts() -> None:
    book = parse_scrip_master(SAMPLE, ("NIFTY",))
    first, second = book[41001], book[41002]
    assert (first.expiry, second.expiry) == (date(2026, 12, 1), date(2026, 12, 22))
    assert (first.strike, first.option, first.kind) == (20000.0, "CE", "OPT")
    assert book[41003].option == "PE"


def test_futures_have_no_strike_or_option_type() -> None:
    fut = parse_scrip_master(SAMPLE, ("NIFTY",))[35001]
    assert (fut.kind, fut.strike, fut.option, fut.expiry) == ("FUT", None, None, date(2026, 11, 24))


@pytest.mark.parametrize(
    ("on", "near", "nxt"),
    [
        (date(2026, 11, 23), 35001, 35002),  # day before expiry
        (date(2026, 11, 24), 35001, 35002),  # expiry day: expiring contract is still near-month
        (date(2026, 11, 25), 35002, 35003),  # rolled
    ],
)
def test_near_and_next_month_future(on: date, near: int, nxt: int) -> None:
    book = parse_scrip_master(SAMPLE, ("NIFTY",))
    got_near, got_next = near_next_future(book, "NIFTY", on)
    assert (got_near.security_id, got_next.security_id) == (near, nxt)


def test_missing_second_future_raises() -> None:
    book = parse_scrip_master(SAMPLE, ("NIFTY",))
    with pytest.raises(LookupError):
        near_next_future(book, "NIFTY", date(2026, 12, 30))
