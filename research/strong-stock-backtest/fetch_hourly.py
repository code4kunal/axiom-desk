"""Download 1h bars for the Nifty 500 list (yfinance keeps only the last 730 days).

Writes data/cache/india_1h.pkl (git-ignored). Run: python fetch_hourly.py
"""

import pandas as pd
import run
import yfinance as yf


def main():
    tick, _, _ = run.universe("india")
    raw = yf.download(
        tick, period="730d", interval="1h", auto_adjust=False, progress=False, threads=True
    )
    px = {f: raw[f].reindex(columns=tick) for f in ("Open", "High", "Low", "Close", "Volume")}
    px = {f: v.tz_convert("Asia/Kolkata").tz_localize(None) for f, v in px.items()}
    pd.to_pickle(px, run.DATA / "cache" / "india_1h.pkl")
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
