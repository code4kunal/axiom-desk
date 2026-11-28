"""Free daily OHLCV from NSE's official bhavcopy archive -> local SQLite. No broker needed.

Prices are NOT adjusted for splits/bonuses; symbols with a split-like overnight drop are skipped.
"""

import datetime as dt
import io
import sqlite3
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd
import requests

if TYPE_CHECKING:
    import core

DB = Path(__file__).with_name("eod.db")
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
SPLIT_LIKE = 0.6  # open/prev_close below this ~ split or bonus, not a real move


def connect(path: str | Path = DB) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute(
        "create table if not exists eod(date text, symbol text, series text, open real, high real,"
        " low real, close real, volume real, primary key(date, symbol))"
    )
    con.execute("create table if not exists nodata(date text primary key)")  # weekends/holidays
    return con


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
    con: sqlite3.Connection | None = None,
    sleep: float = 1.0,
    today: dt.date | None = None,
) -> int:
    """Make sure the last `sessions` trading days are stored; only downloads missing days."""
    con = con or connect()
    have = {d for (d,) in con.execute("select distinct date from eod")}
    skip = {d for (d,) in con.execute("select date from nodata")}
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
                con.executemany(
                    "insert or replace into eod values(?,?,?,?,?,?,?,?)",
                    df.itertuples(index=False, name=None),
                )
                found, misses = found + 1, 0
                if found % 25 == 0:
                    print(f"{found}/{sessions} sessions stored (at {iso})")
            con.commit()
        day -= dt.timedelta(days=1)
    return found


def load(con: sqlite3.Connection | None = None, min_sessions: int = 60) -> dict[str, pd.DataFrame]:
    """{symbol: oldest-first OHLCV DataFrame}; split-suspect symbols dropped."""
    con = con or connect()
    df = pd.read_sql(
        "select date, symbol, open, high, low, close, volume from eod order by symbol, date",
        con,
    )
    out: dict[str, pd.DataFrame] = {}
    suspects: list[str] = []
    for sym, g in df.groupby("symbol", sort=False):
        g = g.reset_index(drop=True)
        if len(g) < min_sessions:
            continue
        # shortcut: drops split/bonus stocks instead of adjusting; add corporate-action adjustment
        # if it hides leaders
        if (g["open"] / g["close"].shift(1)).min() < SPLIT_LIKE:
            suspects.append(str(sym))
            continue
        out[str(sym)] = g
    if suspects:
        print(f"skipped {len(suspects)} split/bonus-suspect symbols (unadjusted data)")
    return out


def tick_for(price: float) -> float:
    # shortcut: assumes 0.01 below Rs 250 and 0.05 above (UNVERIFIED vs NSE's current tick table)
    return 0.01 if price < 250 else 0.05


def run_screen(
    cfg: dict[str, Any], for_date: str, con: sqlite3.Connection | None = None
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


def sync_indices(con: sqlite3.Connection | None = None, sleep: float = 1.0) -> int:
    """Fetch the index file for every stored equity session that has no index rows yet."""
    con = con or connect()
    con.execute(
        "create table if not exists idx(date text, name text, open real, high real, low real,"
        " close real, volume real, pe real, pb real, primary key(date, name))"
    )
    todo = [d for (d,) in con.execute(
        "select distinct date from eod where date not in (select date from idx) "
        "order by date")]  # fmt: skip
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
        rows = parse_indices(r.text)
        con.executemany(
            "insert or replace into idx values(?,?,?,?,?,?,?,?,?)",
            rows.itertuples(index=False, name=None),
        )
        con.commit()
    return len(todo)


def load_index(con: sqlite3.Connection | None = None, name: str = "Nifty 50") -> pd.DataFrame:
    con = con or connect()
    return pd.read_sql("select * from idx where name = ? order by date", con, params=(name,))


SECTOR_LISTS = (
    "ind_niftytotalmarket_list",
    "ind_niftymicrocap250_list",
)  # ~1,000 stocks with NSE industry


def sync_sectors(con: sqlite3.Connection | None = None) -> dict[str, str]:
    """{symbol: NSE industry} from NSE index constituent files; cached in table `sector`."""
    con = con or connect()
    con.execute("create table if not exists sector(symbol text primary key, industry text)")
    for f in SECTOR_LISTS:
        r = requests.get(f"https://nsearchives.nseindia.com/content/indices/{f}.csv",
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)  # fmt: skip
        if r.ok:
            df = pd.read_csv(io.StringIO(r.text))
            con.executemany(
                "insert or replace into sector values(?,?)",
                df[["Symbol", "Industry"]].itertuples(index=False, name=None),
            )
    con.commit()
    return dict(con.execute("select symbol, industry from sector"))
