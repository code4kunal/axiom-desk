import datetime as dt
import io
import zipfile
from pathlib import Path

import nse_eod
import pandas as pd
import pytest

# Real header from BhavCopy_NSE_CM_0_0_0_20261126_F_0000.csv
HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
    "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
    "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)


def row(date: str, sym: str, series: str, o: float, h: float, lo: float, c: float, v: int) -> str:
    return (
        f"{date},{date},CM,NSE,STK,1,INE000000000,{sym},{series},,,,,{sym} LTD,"
        f"{o},{h},{lo},{c},{c},{o},,{c},,,"
        f"{v},{v * c},10,F1,1,,,,,"
    )


def bhav_zip(date: str, rows: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            f"BhavCopy_NSE_CM_0_0_0_{date.replace('-', '')}_F_0000.csv",
            "\n".join([HEADER, *rows]),
        )
    return buf.getvalue()


def test_parse_keeps_eq_be_and_maps_columns() -> None:
    z = bhav_zip(
        "2026-11-26",
        [
            row("2026-11-26", "RELIANCE", "EQ", 1371.1, 1401.7, 1361.8, 1396.2, 20028816),
            row("2026-11-26", "ABC", "BE", 10, 11, 9, 10.5, 500),
            row("2026-11-26", "SMEX", "SM", 50, 51, 49, 50, 100),
            row("2026-11-26", "GSEC", "GS", 100, 100, 100, 100, 1),
        ],
    )
    df = nse_eod.parse(z)
    assert sorted(df["symbol"]) == ["ABC", "RELIANCE"]
    r = df[df["symbol"] == "RELIANCE"].iloc[0]
    assert (r["open"], r["high"], r["low"], r["close"], r["volume"]) == (
        1371.1,
        1401.7,
        1361.8,
        1396.2,
        20028816,
    )


def test_sync_skips_weekends_records_holidays_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dt.date] = []
    holiday = dt.date(2026, 11, 24)

    def fake_fetch(day: dt.date) -> pd.DataFrame | None:
        calls.append(day)
        if day == holiday:
            return None
        return nse_eod.parse(
            bhav_zip(day.isoformat(), [row(day.isoformat(), "X", "EQ", 1, 2, 1, 1.5, 10)])
        )

    monkeypatch.setattr(nse_eod, "fetch", fake_fetch)
    con = nse_eod.connect(tmp_path / "e.db")
    assert nse_eod.sync(5, con=con, sleep=0, today=dt.date(2026, 11, 27)) == 5  # Fri
    assert all(d.weekday() < 5 for d in calls)
    assert [d.isoformat() for d in calls] == [
        "2026-11-27",
        "2026-11-26",
        "2026-11-25",
        "2026-11-24",
        "2026-11-23",
        "2026-11-20",
    ]
    assert con.execute("select date from nodata").fetchall() == [("2026-11-24",)]
    calls.clear()
    nse_eod.sync(5, con=con, sleep=0, today=dt.date(2026, 11, 27))
    assert calls == []  # everything cached, holiday remembered


def test_load_drops_split_suspects(tmp_path: Path) -> None:
    con = nse_eod.connect(tmp_path / "e.db")
    days = pd.bdate_range("2026-01-01", periods=70)
    for i, d in enumerate(days):
        con.execute(
            "insert into eod values(?,?,?,?,?,?,?,?)",
            (d.date().isoformat(), "OK", "EQ", 100, 101, 99, 100, 1000),
        )
        px = 100 if i < 40 else 50  # 1:1 bonus-like halving
        con.execute(
            "insert into eod values(?,?,?,?,?,?,?,?)",
            (d.date().isoformat(), "BONUS", "EQ", px, px + 1, px - 1, px, 1000),
        )
    con.execute(
        "insert into eod values(?,?,?,?,?,?,?,?)",
        ("2026-01-01", "NEW", "EQ", 10, 11, 9, 10, 1),
    )
    data = nse_eod.load(con)
    assert list(data) == ["OK"]  # BONUS dropped as split-like, NEW too short
    assert data["OK"]["date"].is_monotonic_increasing


def test_tick_for() -> None:
    assert nse_eod.tick_for(120) == 0.01 and nse_eod.tick_for(1396.2) == 0.05


def test_parse_old_format_matches_new_columns() -> None:
    text = (
        "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
        "182D040124,TB,99.9,99.9,99.9,99.9,99.9,99.75,2000,199800,29-DEC-2023,1,IN002023Y144,\n"
        "RELIANCE,EQ,2584,2600,2570,2584.95,2585,2580,4500000,1.16e10,29-DEC-2023,150000,INE002A01018,\n"
        "ABC,BE,10,11,9,10.5,10.5,10,500,5250,29-DEC-2023,10,INE000000000,\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("cm29DEC2023bhav.csv", text)
    df = nse_eod.parse_old(buf.getvalue())
    assert list(df.columns) == [
        "date",
        "symbol",
        "series",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    assert sorted(df["symbol"]) == ["ABC", "RELIANCE"]
    r = df[df["symbol"] == "RELIANCE"].iloc[0]
    assert (r["date"], r["close"], r["volume"]) == ("2023-12-29", 2584.95, 4500000)


def test_a_real_crash_is_kept_and_a_bonus_ratio_is_not() -> None:
    crash = pd.DataFrame({"open": [100.0, 55.0], "close": [100.0, 54.0]})  # -45% on news
    bonus = pd.DataFrame({"open": [100.0, 66.9], "close": [100.0, 67.0]})  # 1:2 bonus, 2/3
    assert not nse_eod.split_like(crash)
    assert nse_eod.split_like(bonus)
