"""Point-in-time GARP (growth at a reasonable price) from Yahoo annual statements.

    uv run python garp.py fetch      # refresh garp_raw.csv for universe_liquid.txt (~10 min)

A fiscal year counts only from fy_end + LAG_DAYS (Indian annual results are due within 60 days),
so a backtest never sees a result before it was public. Growth uses net income, not EPS: Yahoo
EPS is not split-adjusted. P/E and market cap use split-adjusted prices and today's share count,
the same basis as nse_eod bars.

Backtest (Jun 2024 - Nov 2026, confirm+partial exits, market switch ON): GARP-pass setups made
+3.0% a trade (n=218, 44% win) vs about -0.2% for the rest. Short sample; chosen after looking.
shortcut: annual data only (Yahoo keeps ~4 years), so growth is fiscal-year YoY, not TTM, and the
TradingView screen's 5-year revenue CAGR and gross-profit growth are dropped.
"""

import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

HERE = Path(__file__).parent
RAW = HERE / "garp_raw.csv"
LAG_DAYS = 60
MIN_MCAP = 1e10  # INR 1,000 crore
MIN_GROWTH = 0.15  # net income and revenue, fiscal-year YoY
MIN_ROE = 0.15
MAX_PEG = 2.0
ITEMS = {"Total Revenue": "revenue", "Net Income Common Stockholders": "ni",
         "Diluted Average Shares": "shares"}  # fmt: skip


def yearly(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per symbol x fiscal year: YoY growth, ROE and the date the year became public."""
    d = raw.dropna(subset=["revenue", "ni"]).sort_values(["symbol", "fy_end"]).copy()
    g = d.groupby("symbol")
    prev_ni, prev_rev = g["ni"].shift(1), g["revenue"].shift(1)
    fy = pd.to_datetime(d["fy_end"])
    yoy = (fy - fy.groupby(d["symbol"]).shift(1)).dt.days.between(300, 430)  # no skipped year
    d["ni_g"] = (d["ni"] / prev_ni - 1).where((prev_ni > 0) & yoy)
    d["rev_g"] = (d["revenue"] / prev_rev - 1).where((prev_rev > 0) & yoy)
    d["roe"] = (d["ni"] / d["equity"]).where(d["equity"] > 0)
    d["shares_now"] = g["shares"].transform("last")  # latest count = adjusted-price basis
    d["known"] = pd.to_datetime(d["fy_end"]) + pd.Timedelta(days=LAG_DAYS)
    return d


def as_of(rows: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    """rows: symbol, signal (date str), close. Adds the latest fiscal year public by each signal
    date, its P/E, PEG, market cap and the verdict `garp`; `has_fund` is False when growth is
    unknown (no prior year, or a loss the year before), and such rows never pass."""
    t = rows.assign(_d=pd.to_datetime(rows["signal"]), _i=range(len(rows))).sort_values("_d")
    cols = ["symbol", "known", "fy_end", "ni", "ni_g", "rev_g", "roe", "shares_now"]
    j = pd.merge_asof(t, y[cols].sort_values("known"), left_on="_d", right_on="known",
                      by="symbol", direction="backward")  # fmt: skip
    eps = j["ni"] / j["shares_now"]
    j["pe"] = (j["close"] / eps).where(eps > 0)
    j["peg"] = j["pe"] / (100 * j["ni_g"]).where(j["ni_g"] > 0)
    j["mcap"] = j["close"] * j["shares_now"]
    j["garp"] = (
        (j["mcap"] >= MIN_MCAP) & (j["ni_g"] > MIN_GROWTH) & (j["rev_g"] > MIN_GROWTH)
        & (j["peg"] > 0) & (j["peg"] <= MAX_PEG) & (j["roe"] > MIN_ROE)
    )  # fmt: skip
    j["has_fund"] = j["ni_g"].notna() & j["rev_g"].notna()
    return j.sort_values("_i").drop(columns=["_d", "_i"]).reset_index(drop=True)


def load(path: Path = RAW) -> pd.DataFrame | None:
    """yearly() of garp_raw.csv, or None when it has not been fetched."""
    return yearly(pd.read_csv(path)) if path.exists() else None


def fetch(symbols: list[str], out: Path = RAW) -> None:
    import requests
    import yfinance as yf
    from yfinance.exceptions import YFException

    rows: list[dict[str, Any]] = []
    failed: list[str] = []
    for i, s in enumerate(symbols):
        try:
            t = yf.Ticker(f"{s}.NS")
            a, b = t.income_stmt, t.balance_sheet
            for fy in a.columns:
                r: dict[str, Any] = {"symbol": s, "fy_end": str(pd.Timestamp(fy).date())}
                col = a[fy].astype(float)
                for k, n in ITEMS.items():
                    r[n] = float(col.get(k, float("nan")))
                eq = b[fy].astype(float) if fy in b.columns else pd.Series(dtype=float)
                r["equity"] = float(eq.get("Stockholders Equity", float("nan")))
                rows.append(r)
        except (KeyError, IndexError, ValueError, YFException, requests.RequestException) as e:
            failed.append(f"{s}: {type(e).__name__}")
        if i % 100 == 0:
            print(f"{i}/{len(symbols)} fetched, {len(failed)} failed", flush=True)
        time.sleep(0.4)
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"{len(rows)} rows, {len(failed)} failed: {failed[:10]}")


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch"]:
        fetch((HERE / "universe_liquid.txt").read_text().split())
    else:
        print(__doc__)
