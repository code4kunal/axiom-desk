"""Fixtures are hand-built in each format's column layout, not real NSE files.

The R229 reconciliation pull against a real file is still owed.
"""

import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from axiom_data import fno_rules
from axiom_data.vendors.bhavcopy import (
    UDIFF_FROM,
    Kind,
    lot_mismatches,
    parse_csv,
    parse_zip,
    url_for,
)

FIX = Path(__file__).parent / "fixtures"


def test_legacy_rows() -> None:
    rows = parse_csv((FIX / "legacy_fo_sample.csv").read_text())
    assert [r.kind for r in rows] == [
        Kind.INDEX_FUT,
        Kind.INDEX_OPT,
        Kind.INDEX_OPT,
        Kind.STOCK_OPT,
    ]
    fut, ce, pe, stk = rows
    assert (
        fut.strike is None and fut.option is None and (fut.close, fut.settle) == (12150.1, 12149.85)
    )
    assert (ce.trade_date, ce.expiry, ce.strike, ce.option) == (
        date(2019, 12, 19),
        date(2019, 12, 26),
        12200.0,
        "CE",
    )
    assert (ce.traded, ce.traded_unit, ce.oi, ce.oi_change, ce.lot) == (
        250000.0,
        "contracts",
        2500000.0,
        120000.0,
        None,
    )
    assert pe.traded == 0.0  # untraded: U16 must treat as no fill
    assert stk.symbol == "RELIANCE"


def test_udiff_rows_skip_unknown_instruments() -> None:
    rows = parse_csv((FIX / "udiff_fo_sample.csv").read_text())
    assert [r.kind for r in rows] == [
        Kind.INDEX_FUT,
        Kind.INDEX_OPT,
        Kind.INDEX_OPT,
        Kind.STOCK_OPT,
    ]
    fut, ce, pe, stk = rows
    assert fut.strike is None and fut.close == 25210.5
    assert (ce.trade_date, ce.expiry, ce.strike, ce.option, ce.lot) == (
        date(2025, 9, 23),
        date(2025, 9, 30),
        25300.0,
        "CE",
        75,
    )
    assert (ce.close, ce.settle, ce.traded, ce.traded_unit, ce.oi_change) == (
        95.5,
        95.65,
        60000000.0,
        "quantity",
        300000.0,
    )
    assert pe.traded == 0.0
    assert stk.lot == 500


def test_unknown_header_raises() -> None:
    with pytest.raises(ValueError):
        parse_csv("SYMBOL,SERIES,OPEN\nRELIANCE,EQ,1\n")


def test_zip_round_trip_and_one_csv_rule(tmp_path: Path) -> None:
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("fo19DEC2019bhav.csv", "﻿" + (FIX / "legacy_fo_sample.csv").read_text())
    assert len(parse_zip(good)) == 4
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("a.csv", "x")
        z.writestr("b.csv", "y")
    with pytest.raises(ValueError):
        parse_zip(bad)


def test_url_switches_format_at_udiff_cutover() -> None:
    assert url_for(date(2019, 12, 19)).endswith("/DERIVATIVES/2019/DEC/fo19DEC2019bhav.csv.zip")
    assert url_for(date(2025, 9, 23)).endswith("/BhavCopy_NSE_FO_0_0_0_20250923_F_0000.csv.zip")
    assert "BhavCopy_NSE_FO" in url_for(UDIFF_FROM)
    assert url_for(UDIFF_FROM - timedelta(days=1)).endswith("bhav.csv.zip")


def test_lot_mismatches_against_sourced_table(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = parse_csv((FIX / "udiff_fo_sample.csv").read_text())
    monkeypatch.setattr(
        fno_rules,
        "LOT_SIZES",
        {
            "NIFTY": ((date(2024, 11, 20), 75, "test"),),
            "RELIANCE": ((date(2024, 11, 20), 250, "test"),),
        },
    )
    assert lot_mismatches(rows) == [("RELIANCE", date(2025, 9, 23), 250, 500)]
