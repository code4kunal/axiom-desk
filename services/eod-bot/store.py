"""SQLite watchlist: one row per setup, keyed by the trading day it is valid for."""

import sqlite3
from pathlib import Path

DB = Path(__file__).with_name("watchlist.db")

SCHEMA = """
create table if not exists setups(
  id integer primary key,
  for_date text not null,
  symbol text not null,
  token integer not null,
  screener text not null,
  side text not null,
  entry real not null, stop real not null, target real not null,
  status text not null default 'pending',
  note text,
  market text not null default 'NSE',
  unique(for_date, symbol, screener)
)"""


def connect(path: str | Path = DB) -> sqlite3.Connection:
    # check_same_thread=False: the ticker callback thread is the only writer while watching
    con = sqlite3.connect(str(path), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute(SCHEMA)
    return con


def add(
    con: sqlite3.Connection,
    for_date: str,
    symbol: str,
    token: int,
    screener: str,
    side: str,
    entry: float,
    stop: float,
    target: float,
    note: str | None = None,
    market: str = "NSE",
) -> None:
    """Insert a setup; re-running the screener for the same day replaces it."""
    con.execute(
        "insert or replace into setups"
        "(for_date,symbol,token,screener,side,entry,stop,target,note,market)"
        " values(?,?,?,?,?,?,?,?,?,?)",
        (for_date, symbol, token, screener, side, entry, stop, target, note, market),
    )
    con.commit()


def latest_batch(
    con: sqlite3.Connection, today: str, market: str | None = None
) -> list[sqlite3.Row]:
    """Per market, setups from its most recent batch valid on or before today (covers holidays)."""
    rows: list[sqlite3.Row] = con.execute(
        "select * from setups where (market, for_date) in"
        " (select market, max(for_date) from setups where for_date <= ? group by market)"
        " order by market, symbol",
        (today,),
    ).fetchall()
    return [r for r in rows if market is None or r["market"] == market]


def active(con: sqlite3.Connection, today: str, market: str = "NSE") -> list[sqlite3.Row]:
    return [r for r in latest_batch(con, today, market) if r["status"] in ("pending", "triggered")]


def set_status(con: sqlite3.Connection, setup_id: int, status: str) -> None:
    con.execute("update setups set status=? where id=?", (status, setup_id))
    con.commit()


def remove(con: sqlite3.Connection, setup_id: int) -> None:
    con.execute("delete from setups where id=?", (setup_id,))
    con.commit()


def update_levels(
    con: sqlite3.Connection,
    setup_id: int,
    entry: float,
    stop: float,
    target: float,
    note: str | None,
) -> None:
    con.execute(
        "update setups set entry=?, stop=?, target=?, note=? where id=?",
        (entry, stop, target, note, setup_id),
    )
    con.commit()
