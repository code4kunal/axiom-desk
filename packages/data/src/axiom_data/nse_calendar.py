"""NSE trading days as dated facts: one holiday list per year, fed to the chart session calendar.

A year with no list raises, so a backtest never treats an unlisted holiday as a trading day.
"""

from datetime import date, timedelta

from axiom_chartmath.bars import SessionCalendar

# UNVERIFIED: entered from memory, not checked against the NSE circular for 2026 trading holidays
# (equity and F&O segment). Circular number not known. Confirm every date before relying on it.
_HOLIDAYS: dict[int, frozenset[date]] = {
    2026: frozenset(
        {
            date(2026, 1, 26),  # Republic Day
            date(2026, 3, 3),  # Holi
            date(2026, 3, 26),  # Ram Navami
            date(2026, 3, 31),  # Mahavir Jayanti
            date(2026, 4, 3),  # Good Friday
            date(2026, 4, 14),  # Ambedkar Jayanti
            date(2026, 5, 1),  # Maharashtra Day
            date(2026, 5, 28),  # Bakri Id
            date(2026, 6, 26),  # Muharram
            date(2026, 9, 14),  # Ganesh Chaturthi
            date(2026, 10, 2),  # Gandhi Jayanti
            date(2026, 10, 20),  # Dussehra
            date(2026, 11, 10),  # Diwali Balipratipada
            date(2026, 11, 24),  # Guru Nanak Jayanti
            date(2026, 12, 25),  # Christmas
        }
    ),
}


def calendar_for(year: int) -> SessionCalendar:
    """Session calendar for `year`; raises when that year's holiday list is not entered."""
    if year not in _HOLIDAYS:
        raise ValueError(f"NSE {year} holiday list not entered")
    return SessionCalendar(holidays=_HOLIDAYS[year])


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in calendar_for(day.year).holidays


def previous_trading_day(day: date) -> date:
    """Last trading day strictly before `day`."""
    prev = day - timedelta(days=1)
    while not is_trading_day(prev):
        prev -= timedelta(days=1)
    return prev
