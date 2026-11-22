"""NSE participant-wise open interest: end-of-day file, published about 19:00-19:55 IST.

Every figure is as of the file's date, never intraday. Layout read from a live file on 2026-11-22;
the header spellings below are UNVERIFIED beyond that single read. Row 1 is a title line, row 2
the header (names may carry trailing spaces), then Client, DII, FII, Pro and TOTAL.
"""

import csv
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from axiom_data.nse_calendar import is_trading_day

PARTICIPANTS = ("Client", "DII", "FII", "Pro")
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"
)

# CSV header (stripped) -> ParticipantRow field. The one place the exact strings live.
COLUMNS = {
    "Future Index Long": "fut_index_long",
    "Future Index Short": "fut_index_short",
    "Future Stock Long": "fut_stock_long",
    "Future Stock Short": "fut_stock_short",
    "Option Index Call Long": "opt_index_call_long",
    "Option Index Put Long": "opt_index_put_long",
    "Option Index Call Short": "opt_index_call_short",
    "Option Index Put Short": "opt_index_put_short",
    "Option Stock Call Long": "opt_stock_call_long",
    "Option Stock Put Long": "opt_stock_put_long",
    "Option Stock Call Short": "opt_stock_call_short",
    "Option Stock Put Short": "opt_stock_put_short",
    "Total Long Contracts": "total_long",
    "Total Short Contracts": "total_short",
}


@dataclass(frozen=True, slots=True)
class ParticipantRow:
    fut_index_long: int
    fut_index_short: int
    fut_stock_long: int
    fut_stock_short: int
    opt_index_call_long: int
    opt_index_put_long: int
    opt_index_call_short: int
    opt_index_put_short: int
    opt_stock_call_long: int
    opt_stock_put_long: int
    opt_stock_call_short: int
    opt_stock_put_short: int
    total_long: int
    total_short: int


@dataclass(frozen=True, slots=True)
class NetChange:
    """Day-on-day change in net (long minus short) open interest, in contracts.

    Calls and puts are netted separately: a long call and a short put are both bullish but are
    different positions, so they are not folded into one number.
    """

    net_index_futures: int
    net_index_calls: int
    net_index_puts: int


class FetchStatus(StrEnum):
    OK = "ok"
    NO_FILE_EXPECTED = "no_file_expected"  # 404 on a weekend or exchange holiday
    LATE = "late"  # 404 on a trading day: not published yet, retry later


@dataclass(frozen=True, slots=True)
class FetchResult:
    status: FetchStatus
    rows: dict[str, ParticipantRow] | None


# (url, headers) -> (status, body); a non-2xx status is returned, not raised.
Transport = Callable[[str, dict[str, str]], tuple[int, bytes]]


def url_for(day: date) -> str:
    return f"https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{day:%d%m%Y}.csv"


def urllib_transport(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def parse_csv(text: str) -> dict[str, ParticipantRow]:
    """Participant (and TOTAL) -> row. Raises ValueError on a missing column or participant."""
    lines = text.splitlines()[1:]  # title row
    reader = csv.DictReader(lines)
    rows: dict[str, ParticipantRow] = {}
    for raw in reader:
        rec = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        missing = [h for h in COLUMNS if h not in rec]
        if missing:
            raise ValueError(f"participant file missing columns: {missing}")
        rows[rec["Client Type"]] = ParticipantRow(
            **{f: int(rec[h].replace(",", "")) for h, f in COLUMNS.items()}
        )
    absent = [p for p in (*PARTICIPANTS, "TOTAL") if p not in rows]
    if absent:
        raise ValueError(f"participant file missing rows: {absent}")
    return rows


def fetch_day(day: date, transport: Transport = urllib_transport) -> FetchResult:
    status, body = transport(url_for(day), {"User-Agent": USER_AGENT})
    if status == 200:
        return FetchResult(FetchStatus.OK, parse_csv(body.decode("utf-8-sig")))
    if status == 404:
        expected = is_trading_day(day)
        return FetchResult(FetchStatus.LATE if expected else FetchStatus.NO_FILE_EXPECTED, None)
    raise RuntimeError(f"participant file {url_for(day)} failed with HTTP {status}")


def _net(r: ParticipantRow) -> NetChange:
    return NetChange(
        net_index_futures=r.fut_index_long - r.fut_index_short,
        net_index_calls=r.opt_index_call_long - r.opt_index_call_short,
        net_index_puts=r.opt_index_put_long - r.opt_index_put_short,
    )


def change(prev: dict[str, ParticipantRow], cur: dict[str, ParticipantRow]) -> dict[str, NetChange]:
    """Per participant, the net position on `cur` minus the net on `prev`."""
    out: dict[str, NetChange] = {}
    for p in PARTICIPANTS:
        a, b = _net(prev[p]), _net(cur[p])
        out[p] = NetChange(
            b.net_index_futures - a.net_index_futures,
            b.net_index_calls - a.net_index_calls,
            b.net_index_puts - a.net_index_puts,
        )
    return out
