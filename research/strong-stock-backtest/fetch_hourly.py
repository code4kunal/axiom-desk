"""Download intraday bars for the Nifty 500 list. yfinance keeps 1h bars for the last 730
days and 15m bars for the last 60 days.

Writes data/cache/india_<interval>.pkl (git-ignored). Run: python fetch_hourly.py [1h|15m]
"""

import sys

import pandas as pd
import run
import yfinance as yf


def main():
    iv = sys.argv[1] if len(sys.argv) > 1 else "1h"
    tick, _, _ = run.universe("india")
    period = {"1h": "730d", "15m": "60d"}[iv]
    raw = yf.download(
        tick, period=period, interval=iv, auto_adjust=False, progress=False, threads=True
    )
    px = {f: raw[f].reindex(columns=tick) for f in ("Open", "High", "Low", "Close", "Volume")}
    px = {f: v.tz_convert("Asia/Kolkata").tz_localize(None) for f, v in px.items()}
    pd.to_pickle(px, run.DATA / "cache" / f"india_{iv}.pkl")
    c = px["Close"]
    print(
        "bars",
        len(c),
        "from",
        c.index.min(),
        "to",
        c.index.max(),
        "tickers with data",
        int(c.notna().any().sum()),
        "of",
        len(tick),
    )


if __name__ == "__main__":
    main()
