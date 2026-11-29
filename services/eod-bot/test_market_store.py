import sqlite3
from pathlib import Path

import duckdb
import intraday_bt as ib
import nse_eod
import pandas as pd

ROW = ("2026-01-02", "X", "EQ", 10.0, 11.0, 9.0, 10.5, 100.0)


def bars(day: str, closes: list[float]) -> pd.DataFrame:
    t = pd.date_range(f"{day} 09:15", periods=len(closes), freq="15min", tz="Asia/Kolkata")
    return pd.DataFrame({"date": t, "open": closes, "high": closes, "low": closes,
                         "close": closes, "volume": 1.0})  # fmt: skip


def test_upsert_replaces_on_primary_key(tmp_path: Path):
    con = nse_eod.connect(tmp_path / "m.duckdb")
    cols = ["date", "symbol", "series", "open", "high", "low", "close", "volume"]
    nse_eod.upsert(con, "eod", pd.DataFrame([ROW], columns=cols))
    nse_eod.upsert(con, "eod", pd.DataFrame([(*ROW[:6], 99.0, 100.0)], columns=cols))
    assert con.execute("select count(*), max(close) from eod").fetchone() == (1, 99.0)


def test_intraday_round_trip_and_vendors_never_mix(tmp_path: Path):
    con = nse_eod.connect(tmp_path / "m.duckdb")
    ib.store(con, "dhan", "X", "2026-01-02", bars("2026-01-02", [1.0, 2.0]))
    ib.store(con, "yf", "X", "2026-01-02", bars("2026-01-02", [5.0, 6.0]))
    got = ib.load_bars(con, "dhan", "X", "2026-01-02")
    assert got["close"].tolist() == [1.0, 2.0]
    assert str(got["date"].iloc[0]) == "2026-01-02 09:15:00+05:30"
    assert con.execute("select count(*) from got15").fetchone() == (2,)


def test_migrate_copies_old_sqlite_stores(tmp_path: Path):
    old = sqlite3.connect(tmp_path / "eod.db")
    old.execute("create table eod(date text, symbol text, series text, open real, high real,"
                " low real, close real, volume real, primary key(date, symbol))")  # fmt: skip
    old.execute("insert into eod values(?,?,?,?,?,?,?,?)", ROW)
    old.execute("create table listing(symbol text, kind text)")
    old.executemany("insert into listing values(?,?)", [("X", "equity"), ("NIFTYBEES", "etf")])
    old.commit()
    intra = sqlite3.connect(tmp_path / "intraday_dhan.db")
    intra.execute("create table bars(symbol text, date text, open real, high real, low real,"
                  " close real, volume real)")  # fmt: skip
    intra.execute("insert into bars values('X','2026-01-02T09:15:00+05:30',1,1,1,1,1)")
    intra.execute("create table got(symbol text, day text)")
    intra.execute("insert into got values('X','2026-01-02')")
    intra.commit()
    con = nse_eod.connect(tmp_path / "m.duckdb")
    src = [("dhan", tmp_path / "intraday_dhan.db")]
    nse_eod.migrate(con, tmp_path / "eod.db", src)
    n = nse_eod.migrate(con, tmp_path / "eod.db", src)  # second run must be idempotent
    assert n == {"eod": 1, "listing": 2, "bars15:dhan": 1}
    assert con.execute("select count(*) from listing").fetchone() == (2,)
    assert nse_eod.listings(con) == {"equity": {"X"}, "etf": {"NIFTYBEES"}}
    assert ib.load_bars(con, "dhan", "X", "2026-01-02")["close"].tolist() == [1.0]


def test_export_parquet_partitions_by_year(tmp_path: Path):
    con = nse_eod.connect(tmp_path / "m.duckdb")
    cols = ["date", "symbol", "series", "open", "high", "low", "close", "volume"]
    nse_eod.upsert(con, "eod", pd.DataFrame([ROW, ("2025-12-31", *ROW[1:])], columns=cols))
    nse_eod.export_parquet(con, tmp_path / "pq")
    assert sorted(p.name for p in (tmp_path / "pq" / "eod").iterdir()) == ["year=2025", "year=2026"]
    back = duckdb.connect().execute(f"select count(*) from '{tmp_path}/pq/eod/*/*.parquet'")
    assert back.fetchall() == [(2,)]


def test_adjust_makes_a_bonus_continuous_and_backfills_missing_vendor_days():
    # 1:1 bonus ex-date on day 3: NSE 200 -> 100; vendor reports history halved; day 1 missing
    g = pd.DataFrame({"date": ["d1", "d2", "d3", "d4"], "open": [198.0, 200, 101, 102],
                      "high": [202.0, 204, 103, 104], "low": [196.0, 198, 99, 100],
                      "close": [200.0, 202, 102, 103], "volume": [10.0, 10, 20, 20]})  # fmt: skip
    vendor = pd.Series({"d2": 101.0, "d3": 102.0, "d4": 103.0})
    a = nse_eod.adjust(g, vendor)
    assert a["close"].tolist() == [100.0, 101.0, 102.0, 103.0]
    assert a["open"].iloc[2] / a["close"].iloc[1] > 0.99  # no fake -50% gap
    assert a["volume"].tolist() == [20.0, 20.0, 20.0, 20.0]


def test_load_adjusts_vendor_symbols_and_keeps_split_suspect_rule_for_the_rest(tmp_path: Path):
    con = nse_eod.connect(tmp_path / "m.duckdb")
    cols = ["date", "symbol", "series", "open", "high", "low", "close", "volume"]
    rows = [(f"2026-01-0{i}", s, "EQ", o, o, o, o, 1.0)
            for s in ("A", "B") for i, o in enumerate([100.0, 100.0, 50.0], start=1)]  # fmt: skip
    nse_eod.upsert(con, "eod", pd.DataFrame(rows, columns=cols))
    adj = pd.DataFrame({"symbol": "A", "date": ["2026-01-01", "2026-01-02", "2026-01-03"],
                        "close": [50.0, 50.0, 50.0]})  # fmt: skip
    nse_eod.upsert(con, "adj", adj)
    data = nse_eod.load(con, min_sessions=1)
    assert set(data) == {"A"} and data["A"]["close"].tolist() == [50.0, 50.0, 50.0]


def test_replace_table_overwrites_previous_run(tmp_path: Path):
    con = nse_eod.connect(tmp_path / "m.duckdb")
    nse_eod.replace_table(con, "bt_trades", pd.DataFrame({"a": [1, 2, 3]}))
    nse_eod.replace_table(con, "bt_trades", pd.DataFrame({"a": [9]}))
    assert con.execute("select * from bt_trades").fetchall() == [(9,)]
