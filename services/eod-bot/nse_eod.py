"""Free daily OHLCV from NSE's official bhavcopy archive -> local DuckDB store. No broker needed.

One file (market.duckdb) holds daily bars, index closes, 15-min bars and NSE reference lists;
export_parquet() writes year-partitioned Parquet snapshots. Single writer process at a time.

Prices are NOT adjusted for splits/bonuses; symbols with a split-like overnight drop are skipped.
"""

import datetime as dt
import io
import sqlite3
import time
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import pandas as pd
import requests

if TYPE_CHECKING:
    import core

DB = Path(__file__).with_name("market.duckdb")
OLD_DB = Path(__file__).with_name("eod.db")  # pre-DuckDB SQLite store; see migrate()
Con = duckdb.DuckDBPyConnection
SCHEMA = (
    "create table if not exists eod(date text, symbol text, series text, open double, high double,"
    " low double, close double, volume double, primary key(date, symbol))",
    "create table if not exists nodata(date text primary key)",  # weekends/holidays
    "create table if not exists idx(date text, name text, open double, high double, low double,"
    " close double, volume double, pe double, pb double, primary key(date, name))",
    "create table if not exists sector(symbol text primary key, industry text)",
    "create table if not exists listing(symbol text, kind text)",
    "create table if not exists bars15(source text, symbol text, date text, open double,"
    " high double, low double, close double, volume double, primary key(source, symbol, date))",
    "create table if not exists got15(source text, symbol text, day text,"
    " primary key(source, symbol, day))",
    # split/bonus-adjusted closes from a vendor (Dhan); only used to derive adjustment factors
    "create table if not exists adj(symbol text, date text, close double,"
    " primary key(symbol, date))",
)
URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
OLD_URL = "https://nsearchives.nseindia.com/content/historical/EQUITIES/{d:%Y}/{mon}/cm{d:%d}{mon}{d:%Y}bhav.csv.zip"
SERIES = ("EQ", "BE")  # BE = trade-for-trade equity; SME (SM/ST) excluded
COLS = {
    "TckrSymb": "symbol",
    "SctySrs": "series",
    "OpnPric": "open",
    "HghPric": "high",
    "LwPric": "low",
    "ClsPric": "close",
    "TtlTradgVol": "volume",
}
SPLIT_LIKE = 0.7  # open/prev_close below this may be a split or bonus (2/3 = 1:2 bonus)...
SPLIT_RATIOS = (1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10, 2 / 3)  # ...only if it sits on one of these


def split_like(g: pd.DataFrame, tol: float = 0.03) -> bool:
    """A gap-down near a standard split/bonus ratio. Other big gaps are real crashes and stay
    in the data (dropping them removes exactly the worst losers: survivorship bias)."""
    r = (g["open"] / g["close"].shift(1)).to_numpy(float)
    r = r[r < SPLIT_LIKE]
    return any(abs(x / k - 1) <= tol for x in r for k in SPLIT_RATIOS)


def connect(path: str | Path = DB) -> Con:
    con = duckdb.connect(str(path))
    for sql in SCHEMA:
        con.execute(sql)
    return con


def upsert(con: Con, table: str, df: pd.DataFrame) -> None:
    """Insert-or-replace a DataFrame whose columns are in the table's column order."""
    con.register("_rows", df)
    try:
        con.execute(f"insert or replace into {table} select * from _rows")
    finally:
        con.unregister("_rows")


def parse(zip_bytes: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        df = pd.read_csv(z.open(name), usecols=["TradDt", *COLS])
    df = df[df["SctySrs"].isin(SERIES)].rename(columns={**COLS, "TradDt": "date"})
    return df[["date", "symbol", "series", "open", "high", "low", "close", "volume"]]


def fetch(day: dt.date) -> pd.DataFrame | None:
    """DataFrame for one session, or None if NSE has no file (holiday/weekend/not yet published)."""
    r = requests.get(URL.format(d=day), headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    if r.status_code == 404:  # before 2024 NSE only has the old-format file
        r = requests.get(OLD_URL.format(d=day, mon=day.strftime("%b").upper()),
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)  # fmt: skip
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return parse_old(r.content)
    r.raise_for_status()
    return parse(r.content)


def parse_old(zip_bytes: bytes) -> pd.DataFrame:
    """Pre-UDiFF bhavcopy (cmDDMONYYYYbhav.csv) -> same columns as parse()."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        df = pd.read_csv(z.open(z.namelist()[0]))
    df = df[df["SERIES"].isin(SERIES)]
    return pd.DataFrame({
        "date": pd.to_datetime(df["TIMESTAMP"], format="%d-%b-%Y").dt.date.astype(str),
        "symbol": df["SYMBOL"], "series": df["SERIES"], "open": df["OPEN"], "high": df["HIGH"],
        "low": df["LOW"], "close": df["CLOSE"], "volume": df["TOTTRDQTY"],
    })  # fmt: skip


def sync(
    sessions: int = 300,
    con: Con | None = None,
    sleep: float = 1.0,
    today: dt.date | None = None,
) -> int:
    """Make sure the last `sessions` trading days are stored; only downloads missing days."""
    con = con or connect()
    have = {d for (d,) in con.execute("select distinct date from eod").fetchall()}
    skip = {d for (d,) in con.execute("select date from nodata").fetchall()}
    day = today or dt.date.today()
    found, misses = 0, 0
    while found < sessions and misses < 15:  # 15 straight misses = archive gap or blocked; stop
        iso = day.isoformat()
        if day.weekday() >= 5 or iso in skip:
            day -= dt.timedelta(days=1)
            continue
        if iso in have:
            found, misses = found + 1, 0
        else:
            df = fetch(day)
            time.sleep(sleep)  # be polite to NSE's archive
            if df is None:
                if day < dt.date.today():  # today's file may just not be published yet
                    con.execute("insert or ignore into nodata values(?)", (iso,))
                misses += 1
            else:
                upsert(con, "eod", df)
                found, misses = found + 1, 0
                if found % 25 == 0:
                    print(f"{found}/{sessions} sessions stored (at {iso})")
            con.commit()
        day -= dt.timedelta(days=1)
    return found


def replace_table(con: Con, table: str, df: pd.DataFrame) -> None:
    """Overwrite `table` with df (backtest outputs: one run's results, not history)."""
    con.register("_df", df)
    try:
        con.execute(f"create or replace table {table} as select * from _df")
    finally:
        con.unregister("_df")


def adjust(g: pd.DataFrame, adj_close: pd.Series) -> pd.DataFrame:
    """Scale unadjusted NSE bars onto the vendor's split/bonus-adjusted scale.
    factor = vendor close / NSE close per date (1 after the last corporate action); dates the
    vendor lacks take the next known factor, since an adjustment applies to all earlier history."""
    f = adj_close.reindex(g["date"]).to_numpy() / g["close"].to_numpy()
    f = pd.Series(f).bfill().ffill().fillna(1.0).to_numpy()
    out = g.copy()
    for k in ("open", "high", "low", "close"):
        out[k] = g[k].to_numpy() * f
    out["volume"] = g["volume"].to_numpy() / f
    return out


def load(con: Con | None = None, min_sessions: int = 60) -> dict[str, pd.DataFrame]:
    """{symbol: oldest-first OHLCV DataFrame}. Symbols with vendor-adjusted closes (table adj)
    are adjusted for splits/bonuses; the rest are dropped if they show a split-like gap."""
    con = con or connect()
    df = con.execute(
        "select date, symbol, open, high, low, close, volume from eod order by symbol, date"
    ).df()
    adj = con.execute("select symbol, date, close from adj").df()
    adj_by = {str(s): a.set_index("date")["close"] for s, a in adj.groupby("symbol")}
    out: dict[str, pd.DataFrame] = {}
    suspects: list[str] = []
    for sym, g in df.groupby("symbol", sort=False):
        g = g.reset_index(drop=True)
        if len(g) < min_sessions:
            continue
        if str(sym) in adj_by:
            out[str(sym)] = adjust(g, adj_by[str(sym)])
            continue
        if split_like(g):
            suspects.append(str(sym))
            continue
        out[str(sym)] = g
    print(f"adjusted {len(adj_by)} symbols; skipped {len(suspects)} unadjusted split-suspects")
    return out


def sync_adjusted(con: Con, years: float = 3.5) -> int:
    """Fetch Dhan daily closes (split/bonus-adjusted) for every EQ symbol into table adj."""
    import dhan_io

    dh, _ = dhan_io.client()
    ids = dhan_io.instruments()
    have = {r[0] for r in con.execute("select distinct symbol from adj").fetchall()}
    syms = [
        r[0] for r in con.execute("select distinct symbol from eod where series='EQ'").fetchall()
    ]
    to = dt.date.today()
    fr = to - dt.timedelta(days=int(365 * years))
    n = 0
    for k, sym in enumerate(sorted(syms)):
        if sym in have or sym not in ids:
            continue
        try:
            resp = dh.historical_daily_data(
                ids[sym]["security_id"], dhan_io.NSE_EQ, "EQUITY", fr.isoformat(), to.isoformat()
            )
            bars = dhan_io.bars_from_response(resp)
        except dhan_io.DhanError as e:  # one bad symbol must not abort the rest
            print(f"skip {sym}: {e}")
            continue
        finally:
            time.sleep(dhan_io.HIST_SLEEP)
        if bars.empty:
            continue
        rows = pd.DataFrame({"symbol": sym, "date": bars["date"].dt.strftime("%Y-%m-%d"),
                             "close": bars["close"].astype(float)})  # fmt: skip
        upsert(con, "adj", rows.drop_duplicates("date", keep="last"))
        n += 1
        if k % 100 == 0:
            print(f"adjusted closes {k}/{len(syms)}")
    return n


def tick_for(price: float) -> float:
    # shortcut: assumes 0.01 below Rs 250 and 0.05 above (UNVERIFIED vs NSE's current tick table)
    return 0.01 if price < 250 else 0.05


def run_screen(
    cfg: dict[str, Any], for_date: str, con: Con | None = None
) -> "list[tuple[str, core.Setup]]":
    """Screen every stored NSE symbol on bhavcopy candles; save hits to the watchlist."""
    import core
    import notify
    import store

    data = load(con)
    wl = store.connect()
    hits: list[tuple[str, core.Setup]] = []
    for sym, df in data.items():
        tick = tick_for(df["close"].iloc[-1])
        for sc in cfg["screeners"]:
            setup = core.screen_one(df, sc, tick=tick)
            if setup:
                store.add(wl, for_date, sym, 0, **setup)
                hits.append((sym, setup))
    asof = max(df["date"].iloc[-1] for df in data.values()) if data else "n/a"
    by: dict[str, list[str]] = {}
    for s, x in hits:
        by.setdefault(x["screener"], []).append(
            f"{s}  E {x['entry']}  SL {x['stop']}  T {x['target']}"
        )
    body = "\n".join(f"[{k}] {len(v)}\n" + "\n".join(v) for k, v in by.items())
    notify.send(
        f"NSE screen on {asof} candles, {len(data)} symbols -> {len(hits)} setups "
        f"for {for_date}\n{body}"
    )
    return hits


IDX_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv"


def parse_indices(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), na_values=["-"])
    out = pd.DataFrame({
        "date": pd.to_datetime(df["Index Date"], format="%d-%m-%Y").dt.date.astype(str),
        "name": df["Index Name"], "open": df["Open Index Value"], "high": df["High Index Value"],
        "low": df["Low Index Value"], "close": df["Closing Index Value"], "volume": df["Volume"],
        "pe": df["P/E"], "pb": df["P/B"],
    })  # fmt: skip
    return out


def sync_indices(con: Con | None = None, sleep: float = 1.0) -> int:
    """Fetch the index file for every stored equity session that has no index rows yet."""
    con = con or connect()
    todo = [d for (d,) in con.execute(
        "select distinct date from eod where date not in (select date from idx) "
        "order by date").fetchall()]  # fmt: skip
    for iso in todo:
        r = requests.get(
            IDX_URL.format(d=dt.date.fromisoformat(iso)),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        time.sleep(sleep)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        upsert(con, "idx", parse_indices(r.text))
    return len(todo)


def load_index(con: Con | None = None, name: str = "Nifty 50") -> pd.DataFrame:
    con = con or connect()
    return con.execute("select * from idx where name = ? order by date", [name]).df()


SECTOR_LISTS = (
    "ind_niftytotalmarket_list",
    "ind_niftymicrocap250_list",
)  # ~1,000 stocks with NSE industry


def sync_sectors(con: Con | None = None) -> dict[str, str]:
    """{symbol: NSE industry} from NSE index constituent files; cached in table `sector`."""
    con = con or connect()
    for f in SECTOR_LISTS:
        r = requests.get(f"https://nsearchives.nseindia.com/content/indices/{f}.csv",
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)  # fmt: skip
        if r.ok:
            df = pd.read_csv(io.StringIO(r.text))
            upsert(con, "sector", df[["Symbol", "Industry"]].drop_duplicates("Symbol"))
    return {
        str(k): str(v) for k, v in con.execute("select symbol, industry from sector").fetchall()
    }


LISTINGS = {"equity": ("EQUITY_L", "SYMBOL"), "etf": ("eq_etfseclist", "Symbol")}


def listings(con: Con | None = None) -> dict[str, set[str]]:
    """{"equity": currently listed equities, "etf": currently listed ETFs} from NSE's archive lists;
    cached in table `listing` (fetched once; delete the rows to refresh)."""
    con = con or connect()
    if not con.execute("select 1 from listing limit 1").fetchone():
        for kind, (f, col) in LISTINGS.items():
            r = requests.get(f"https://nsearchives.nseindia.com/content/equities/{f}.csv",
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=30)  # fmt: skip
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            df.columns = df.columns.str.strip()
            syms = df[col].astype(str).str.strip()
            con.executemany("insert into listing values(?,?)", [[s, kind] for s in syms])
    out: dict[str, set[str]] = {k: set() for k in LISTINGS}
    for sym, kind in con.execute("select symbol, kind from listing").fetchall():
        out[str(kind)].add(str(sym))
    return out


def migrate(
    con: Con, old: Path = OLD_DB, intraday: Iterable[tuple[str, Path]] = ()
) -> dict[str, int]:
    """Copy the pre-DuckDB SQLite stores in (idempotent: insert-or-replace). intraday: (source,
    path) of intraday_bt's old SQLite caches. Returns rows per target table."""
    out: dict[str, int] = {}
    if old.exists():
        src = sqlite3.connect(str(old))
        tables = {t for (t,) in src.execute("select name from sqlite_master where type='table'")}
        for t in ("eod", "nodata", "idx", "sector", "listing"):
            if t in tables:
                df = pd.read_sql(f"select * from {t}", src)
                if t == "listing":
                    con.execute("delete from listing")
                    con.register("_rows", df)
                    con.execute("insert into listing select * from _rows")
                    con.unregister("_rows")
                else:
                    upsert(con, t, df)
                out[t] = len(df)
        src.close()
    for source, path in intraday:
        if path.exists():
            src = sqlite3.connect(str(path))
            bars = pd.read_sql("select * from bars", src)
            got = pd.read_sql("select * from got", src)
            src.close()
            bars.insert(0, "source", source)
            got.insert(0, "source", source)
            upsert(con, "bars15", bars)
            upsert(con, "got15", got)
            out[f"bars15:{source}"] = len(bars)
    return out


def export_parquet(con: Con, out_dir: Path) -> None:
    """Year-partitioned Parquet snapshot of the time-series tables (out_dir/<table>/year=YYYY/)."""
    out_dir.mkdir(parents=True, exist_ok=True)  # duckdb creates only the leaf dir
    for t, col in (("eod", "date"), ("idx", "date"), ("bars15", "date")):
        dest = (out_dir / t).as_posix()
        con.execute(f"copy (select *, substr({col}, 1, 4) as year from {t}) to '{dest}'"
                    " (format parquet, partition_by (year), overwrite_or_ignore)")  # fmt: skip
