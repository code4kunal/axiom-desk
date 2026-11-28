"""Snapshot the bars the journal UI charts: adjusted daily OHLCV, 15m bars, Nifty.

    uv run python ui_export.py                    # from market.duckdb (needs no writer running)
    uv run python ui_export.py --db /path/snap.duckdb

Writes ui/bars.parquet, ui/bars15.parquet, ui/nifty.parquet. journal_api.py reads them with an
in-memory DuckDB, so the UI never holds a lock on market.duckdb.
"""

import argparse
from pathlib import Path

import duckdb
import nse_eod
import pandas as pd

OUT = Path(__file__).parent / "ui"


def export(db: str, out: Path = OUT) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(db, read_only=True)
    data = nse_eod.load(con, min_sessions=60)
    bars = pd.concat([g.assign(symbol=s) for s, g in data.items()], ignore_index=True)
    bars = bars[["symbol", "date", "open", "high", "low", "close", "volume"]]
    mem = duckdb.connect()  # no pyarrow in the env; DuckDB writes the Parquet
    mem.register("_bars", bars)
    mem.execute(f"copy _bars to '{out / 'bars.parquet'}' (format parquet)")
    q15 = "select source, symbol, date, open, high, low, close, volume from bars15"
    b15 = con.execute(q15).df()
    mem.register("_b15", b15)
    mem.execute(f"copy _b15 to '{out / 'bars15.parquet'}' (format parquet)")
    nifty = nse_eod.load_index(con)
    mem.register("_nifty", nifty)
    mem.execute(f"copy _nifty to '{out / 'nifty.parquet'}' (format parquet)")
    con.close()
    return {"bars": len(bars), "bars15": len(b15), "nifty": len(nifty)}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=str(nse_eod.DB))
    a = p.parse_args(argv)
    print(export(a.db))


if __name__ == "__main__":
    main()
