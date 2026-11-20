"""NSE F&O bhavcopy: legacy (fo*bhav.csv) and UDiFF formats into one row shape (options wizard U3).

Verified 2026-11-20 against real files fo19DEC2019bhav.csv.zip (32,974 rows) and
BhavCopy_NSE_FO_0_0_0_20250923_F_0000.csv.zip (32,316 rows): headers, URLs and every row parse.
UDiFF TtlTradgVol is a contract count (turnover / (vol * lot * price ref) = 1.00 at the median).
The UDiFF cutover date is still UNVERIFIED.
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path

# NSE switched F&O bhavcopy to UDiFF; first UDiFF trade date (UNVERIFIED).
UDIFF_FROM = date(2024, 7, 8)


class Kind(StrEnum):
    INDEX_FUT = "index_fut"
    INDEX_OPT = "index_opt"
    STOCK_FUT = "stock_fut"
    STOCK_OPT = "stock_opt"


_LEGACY_KIND = {
    "FUTIDX": Kind.INDEX_FUT,
    "OPTIDX": Kind.INDEX_OPT,
    "FUTSTK": Kind.STOCK_FUT,
    "OPTSTK": Kind.STOCK_OPT,
}
_UDIFF_KIND = {
    "IDF": Kind.INDEX_FUT,
    "IDO": Kind.INDEX_OPT,
    "STF": Kind.STOCK_FUT,
    "STO": Kind.STOCK_OPT,
}


@dataclass(frozen=True, slots=True)
class FoRow:
    trade_date: date
    symbol: str
    kind: Kind
    expiry: date
    strike: float | None  # None for futures
    option: str | None  # "CE", "PE" or None for futures
    open: float
    high: float
    low: float
    close: float
    settle: float
    contracts: float  # contracts traded; zero means no trade that day, so no fill (U16)
    oi: float
    oi_change: float
    lot: int | None  # UDiFF only


def url_for(on: date) -> str:
    """Archive URL of the day's file (UNVERIFIED).

    Example: .../DERIVATIVES/2019/DEC/fo26DEC2019bhav.csv.zip
    """
    if on >= UDIFF_FROM:
        return f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{on:%Y%m%d}_F_0000.csv.zip"
    mon = f"{on:%b}".upper()
    return (
        "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/"
        f"{on:%Y}/{mon}/fo{on:%d}{mon}{on:%Y}bhav.csv.zip"
    )


def _num(s: str) -> float:
    s = s.strip()
    return float(s) if s and s != "-" else 0.0


def _legacy(r: dict[str, str]) -> FoRow | None:
    kind = _LEGACY_KIND.get(r["INSTRUMENT"].strip())
    if kind is None:
        return None
    opt = r["OPTION_TYP"].strip()
    is_opt = opt in ("CE", "PE")
    return FoRow(
        trade_date=datetime.strptime(r["TIMESTAMP"].strip(), "%d-%b-%Y").date(),
        symbol=r["SYMBOL"].strip(),
        kind=kind,
        expiry=datetime.strptime(r["EXPIRY_DT"].strip(), "%d-%b-%Y").date(),
        strike=_num(r["STRIKE_PR"]) if is_opt else None,
        option=opt if is_opt else None,
        open=_num(r["OPEN"]),
        high=_num(r["HIGH"]),
        low=_num(r["LOW"]),
        close=_num(r["CLOSE"]),
        settle=_num(r["SETTLE_PR"]),
        contracts=_num(r["CONTRACTS"]),
        oi=_num(r["OPEN_INT"]),
        oi_change=_num(r["CHG_IN_OI"]),
        lot=None,
    )


def _udiff(r: dict[str, str]) -> FoRow | None:
    kind = _UDIFF_KIND.get(r["FinInstrmTp"].strip())
    if kind is None:
        return None
    opt = r["OptnTp"].strip()
    is_opt = opt in ("CE", "PE")
    lot = r.get("NewBrdLotQty", "").strip()
    return FoRow(
        trade_date=date.fromisoformat(r["TradDt"].strip()),
        symbol=r["TckrSymb"].strip(),
        kind=kind,
        expiry=date.fromisoformat(r["XpryDt"].strip()),
        strike=_num(r["StrkPric"]) if is_opt else None,
        option=opt if is_opt else None,
        open=_num(r["OpnPric"]),
        high=_num(r["HghPric"]),
        low=_num(r["LwPric"]),
        close=_num(r["ClsPric"]),
        settle=_num(r["SttlmPric"]),
        contracts=_num(r["TtlTradgVol"]),
        oi=_num(r["OpnIntrst"]),
        oi_change=_num(r["ChngInOpnIntrst"]),
        lot=int(float(lot)) if lot else None,
    )


def parse_csv(text: str) -> list[FoRow]:
    """Rows of a bhavcopy CSV in either format; rows of unknown instrument types are skipped."""
    reader = csv.DictReader(io.StringIO(text))
    header = set(reader.fieldnames or ())
    if {"INSTRUMENT", "SETTLE_PR", "TIMESTAMP"} <= header:
        convert = _legacy
    elif {"FinInstrmTp", "SttlmPric", "TradDt"} <= header:
        convert = _udiff
    else:
        raise ValueError(f"not an F&O bhavcopy header: {sorted(header)[:8]}")
    rows = [convert({k.strip(): v for k, v in r.items() if k is not None}) for r in reader]
    return [r for r in rows if r is not None]


def parse_zip(path: Path) -> list[FoRow]:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"expected one CSV in {path.name}, found {names}")
        return parse_csv(z.read(names[0]).decode("utf-8-sig"))


def lot_mismatches(rows: list[FoRow]) -> list[tuple[str, date, int, int]]:
    """(symbol, date, table lot, file lot) wherever a UDiFF lot disagrees with the lot table."""
    from axiom_data.fno_rules import lot_size

    seen: dict[tuple[str, date], int] = {}
    for r in rows:
        if r.lot is not None:
            seen.setdefault((r.symbol, r.trade_date), r.lot)
    out: list[tuple[str, date, int, int]] = []
    for (symbol, on), file_lot in sorted(seen.items()):
        try:
            table_lot = lot_size(symbol, on)
        except KeyError:
            continue
        if table_lot != file_lot:
            out.append((symbol, on, table_lot, file_lot))
    return out
