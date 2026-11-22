"""Dhan scrip-master (compact CSV) reduced to NSE index futures and options.

Contracts are keyed by security id, never by trading symbol: weekly expiries share a symbol
such as NIFTY-Dec2026-20000-CE.
"""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

# UNVERIFIED (file not fetched): column names SEM_EXM_EXCH_ID, SEM_SMST_SECURITY_ID,
# SEM_INSTRUMENT_NAME (FUTIDX/OPTIDX), SEM_TRADING_SYMBOL, SEM_LOT_UNITS, SEM_EXPIRY_DATE
# ("YYYY-MM-DD HH:MM:SS"), SEM_STRIKE_PRICE, SEM_OPTION_TYPE (CE/PE/other for futures).


KINDS: dict[str, Literal["FUT", "OPT"]] = {"FUTIDX": "FUT", "OPTIDX": "OPT"}


@dataclass(frozen=True, slots=True)
class Contract:
    security_id: int
    underlying: str
    kind: Literal["FUT", "OPT"]
    expiry: date
    strike: float | None
    option: Literal["CE", "PE"] | None
    lot_size: int


def parse_scrip_master(path: Path, underlyings: tuple[str, ...]) -> dict[int, Contract]:
    book: dict[int, Contract] = {}
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            kind = KINDS.get(r["SEM_INSTRUMENT_NAME"])
            # underlying is the text before the first dash, e.g. NIFTY in NIFTY-Dec2026-FUT
            under = r["SEM_TRADING_SYMBOL"].split("-")[0]
            if r["SEM_EXM_EXCH_ID"] != "NSE" or kind is None or under not in underlyings:
                continue
            opt = r["SEM_OPTION_TYPE"] if kind == "OPT" else None
            if kind == "OPT" and opt not in ("CE", "PE"):
                continue
            sid = int(r["SEM_SMST_SECURITY_ID"])
            book[sid] = Contract(
                security_id=sid,
                underlying=under,
                kind=kind,
                expiry=date.fromisoformat(r["SEM_EXPIRY_DATE"][:10]),
                strike=float(r["SEM_STRIKE_PRICE"]) if kind == "OPT" else None,
                option="CE" if opt == "CE" else "PE" if opt == "PE" else None,
                lot_size=int(float(r["SEM_LOT_UNITS"])),
            )
    return book


def near_next_future(
    book: dict[int, Contract], underlying: str, on: date
) -> tuple[Contract, Contract]:
    """Near and next month futures on `on`.

    A contract is near-month through its expiry day (expiry >= on); it rolls out the day after.
    """
    live = sorted(
        (
            c
            for c in book.values()
            if c.kind == "FUT" and c.underlying == underlying and c.expiry >= on
        ),
        key=lambda c: c.expiry,
    )
    if len(live) < 2:
        raise LookupError(f"fewer than two {underlying} futures live on {on}")
    return live[0], live[1]
