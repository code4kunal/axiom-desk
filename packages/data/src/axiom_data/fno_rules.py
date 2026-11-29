"""NSE F&O contract rules as dated facts (platform U5, options wizard U3, R238).

Every rule is looked up by trade date, so a backtest uses the rules in force that day.
Sources: docs/research/2026-11-12-options-benchmark.md section 4.3.
"""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True, slots=True)
class RuleChange:
    effective: date
    what: str
    source: str


# Backtests split at these dates (R238).
RULE_CHANGES = (
    RuleChange(
        date(2024, 11, 20),
        "Minimum contract value Rs 15 lakh, lot sizes reset; one weekly index expiry per exchange "
        "(NSE keeps Nifty 50; BankNifty, FinNifty, MidcapSelect weeklies end)",
        "SEBI/HO/MRD/TPD-1/P/CIR/2024/132",
    ),
    RuleChange(
        date(2025, 9, 1),
        "NSE expiries move from Thursday to Tuesday",
        "Business Standard 2025-08-28; SEBI approval of NSE Tuesday expiry",
    ),
)

_TUESDAY_FROM = date(2025, 9, 1)
_WEEKLY_INDEX_CUT = date(2024, 11, 20)
WEEKLY_INDICES_BEFORE_CUT = frozenset({"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"})


def expiry_weekday(on: date) -> int:
    """Scheduled NSE expiry weekday for contracts trading on `on` (Monday=0)."""
    return calendar.TUESDAY if on >= _TUESDAY_FROM else calendar.THURSDAY


def has_weekly_expiry(symbol: str, on: date) -> bool:
    if symbol == "NIFTY":
        return True
    return on < _WEEKLY_INDEX_CUT and symbol in WEEKLY_INDICES_BEFORE_CUT


def scheduled_monthly_expiry(year: int, month: int) -> date:
    """Last scheduled expiry weekday of the month, before any holiday shift.

    shortcut: no holiday calendar yet, so a holiday expiry is not moved earlier; the bhavcopy expiry
    column is authoritative for real contracts. Upgrade when the platform trading calendar lands.
    """
    last = date(year, month, calendar.monthrange(year, month)[1])
    weekday = expiry_weekday(last)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


# Lot sizes by symbol: (effective date, lot, source), ascending. Filled from sourced NSE circulars;
# from the UDiFF era the bhavcopy lot column is used and checked against this table.
LOT_SIZES: dict[str, tuple[tuple[date, int, str], ...]] = {}


def lot_size(symbol: str, on: date) -> int:
    """Lot size in force on `on`.

    Raises KeyError rather than guess when no sourced entry covers it.
    """
    entries = [e for e in LOT_SIZES.get(symbol, ()) if e[0] <= on]
    if not entries:
        raise KeyError(f"no sourced lot size for {symbol} on {on}; add an NSE circular entry")
    return max(entries)[1]


def split_periods(start: date, end: date) -> list[tuple[date, date]]:
    """[start, end] cut at every rule change inside it; each period is (first day, last day)."""
    cuts = [c.effective for c in RULE_CHANGES if start < c.effective <= end]
    edges = [start, *cuts]
    return [
        (a, (b - timedelta(days=1)))
        for a, b in zip(edges, [*cuts, end + timedelta(days=1)], strict=True)
    ]
