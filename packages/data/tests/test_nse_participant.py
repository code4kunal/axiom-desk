"""The fixture is hand-built in the live file's layout, not a real NSE file."""

from dataclasses import fields, replace
from datetime import date
from pathlib import Path

import pytest
from axiom_data.vendors.nse_participant import (
    PARTICIPANTS,
    FetchStatus,
    ParticipantRow,
    change,
    fetch_day,
    parse_csv,
    url_for,
)

FIXTURE = Path(__file__).parent / "fixtures" / "fao_participant_oi_sample.csv"
TRADING = date(2026, 11, 20)  # Friday
HOLIDAY = date(2026, 11, 10)  # Diwali Balipratipada
SATURDAY = date(2026, 11, 21)


def sample() -> str:
    return FIXTURE.read_text()


def test_url_for() -> None:
    assert url_for(TRADING) == (
        "https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_20112026.csv"
    )


def test_sample_parses_four_participants_summing_to_total() -> None:
    parsed = parse_csv(sample())
    assert set(parsed) == {*PARTICIPANTS, "TOTAL"}
    for f in fields(ParticipantRow):
        assert sum(getattr(parsed[p], f.name) for p in PARTICIPANTS) == getattr(
            parsed["TOTAL"], f.name
        ), f.name


def test_header_trailing_spaces_parse() -> None:
    assert "Future Index Long   ," in sample()  # fixture carries the padded header
    assert parse_csv(sample())["FII"].fut_index_long == 1000


def test_missing_participant_raises() -> None:
    text = "\n".join(ln for ln in sample().splitlines() if not ln.startswith("DII,"))
    with pytest.raises(ValueError, match="DII"):
        parse_csv(text)


def test_missing_column_raises() -> None:
    text = sample().replace("Future Index Short", "Future Index Shortt")
    with pytest.raises(ValueError, match="Future Index Short"):
        parse_csv(text)


def _not_found(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    return 404, b""


def test_404_on_holiday_and_weekend_is_no_file_expected() -> None:
    assert fetch_day(HOLIDAY, _not_found).status is FetchStatus.NO_FILE_EXPECTED
    assert fetch_day(SATURDAY, _not_found).status is FetchStatus.NO_FILE_EXPECTED


def test_404_on_trading_day_is_late() -> None:
    result = fetch_day(TRADING, _not_found)
    assert result.status is FetchStatus.LATE
    assert result.rows is None


def test_ok_fetch_sends_user_agent_and_parses() -> None:
    seen: dict[str, str] = {}

    def transport(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        seen.update(headers)
        assert url == url_for(TRADING)
        return 200, sample().encode()

    result = fetch_day(TRADING, transport)
    assert result.status is FetchStatus.OK
    assert result.rows is not None and result.rows["Pro"].fut_index_long == 5
    assert "Mozilla" in seen["User-Agent"]


def test_other_status_raises() -> None:
    with pytest.raises(RuntimeError, match="500"):
        fetch_day(TRADING, lambda url, headers: (500, b""))


def test_net_change_per_participant() -> None:
    prev = parse_csv(sample())
    cur = dict(prev)
    # FII: index fut long +300, short +100 -> net +200; calls long +50, put short +20
    cur["FII"] = replace(
        prev["FII"],
        fut_index_long=prev["FII"].fut_index_long + 300,
        fut_index_short=prev["FII"].fut_index_short + 100,
        opt_index_call_long=prev["FII"].opt_index_call_long + 50,
        opt_index_put_short=prev["FII"].opt_index_put_short + 20,
    )
    changes = change(prev, cur)
    assert set(changes) == set(PARTICIPANTS)
    assert changes["FII"].net_index_futures == 200
    assert changes["FII"].net_index_calls == 50
    assert changes["FII"].net_index_puts == -20
    assert changes["Client"].net_index_futures == 0
