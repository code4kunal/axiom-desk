"""P/E and P/B mean reversion (vs own median, robust to tiny-earnings years) + earnings-at-peak
check, from Yahoo Finance (free, via yfinance).

shortcut: Yahoo gives ~4 fiscal years of statements, so the median is over ~4 years; upgrade to a
paid/filings source (e.g. Screener export) for 10-year medians.
"""

import time
from collections.abc import Iterable
from typing import Any

import pandas as pd
import requests
import yfinance as yf
from yfinance.exceptions import YFException


def value_check(
    price: float,
    ttm_eps: float,
    annual_eps: "pd.Series[float]",
    bvps_now: float,
    fy_close: "pd.Series[float]",
    fy_bvps: "pd.Series[float]",
) -> dict[str, float]:
    """annual_eps / fy_close / fy_bvps: Series indexed by fiscal-year end. Pure."""
    pe_hist = (fy_close / annual_eps)[annual_eps > 0].dropna()
    pb_hist = (fy_close / fy_bvps)[fy_bvps > 0].dropna()
    pe_now = price / ttm_eps if ttm_eps > 0 else float("nan")
    pb_now = price / bvps_now if bvps_now > 0 else float("nan")
    out: dict[str, float] = {
        "pe_now": pe_now,
        "pe_median": pe_hist.median(),
        "pb_now": pb_now,
        "pb_median": pb_hist.median(),
        "ttm_eps": ttm_eps,
        "eps_best_prior": annual_eps.max(),
        "years": len(pe_hist),
    }
    out["eps_at_peak"] = bool(ttm_eps > 0 and ttm_eps >= annual_eps.max())
    out["pe_below_median"] = bool(len(pe_hist) >= 3 and pe_now < out["pe_median"])
    out["pb_below_median"] = bool(len(pb_hist) >= 3 and pb_now < out["pb_median"])
    out["ok"] = out["eps_at_peak"] and out["pe_below_median"] and out["pb_below_median"]
    return out


def ttm_sum(q_eps: "pd.Series[float]") -> float:
    """Sum of the last 4 quarters if they are consecutive (Yahoo often has gaps), else NaN."""
    q = q_eps.dropna().sort_index().tail(4)
    if len(q) < 4 or (q.index[-1] - q.index[0]).days > 300:
        return float("nan")
    return float(q.sum())


def statement_line(statement: pd.DataFrame, item: str) -> "pd.Series[float]":
    """One line item across fiscal dates (Yahoo statements: items in rows, dates in columns)."""
    return statement.T[item]  # same as .loc[item]; typed as a column lookup


def fetch(symbol: str) -> dict[str, float]:
    t = yf.Ticker(f"{symbol}.NS")
    a, b = t.income_stmt, t.balance_sheet
    annual_eps = statement_line(a, "Diluted EPS").dropna()
    bvps = (
        statement_line(b, "Stockholders Equity") / statement_line(b, "Ordinary Shares Number")
    ).dropna()
    ttm = ttm_sum(statement_line(t.quarterly_income_stmt, "Diluted EPS"))
    if pd.isna(ttm):  # fall back to latest fiscal year
        ttm = float(annual_eps.sort_index().iloc[-1])
    closes = t.history(period="6y", auto_adjust=False)["Close"].dropna()
    idx = closes.index
    if not isinstance(idx, pd.DatetimeIndex):  # old code raised AttributeError here too
        raise TypeError(f"{symbol}: Yahoo history index is {type(idx).__name__}, not dates")
    closes.index = idx.tz_localize(None)
    fy: dict[Any, float] = {d: closes[:d].iloc[-1] for d in annual_eps.index if len(closes[:d])}
    fy_close = pd.Series(fy)
    return value_check(
        float(closes.iloc[-1]),
        ttm,
        annual_eps,
        float(bvps.sort_index().iloc[-1]),
        fy_close,
        bvps.reindex(fy_close.index),
    )


def run(symbols: Iterable[str], sleep: float = 0.5) -> tuple[pd.DataFrame, list[str]]:
    rows: list[dict[str, Any]] = []
    failed: list[str] = []
    for s in symbols:
        try:
            rows.append({"symbol": s, **fetch(s)})
        except (
            KeyError,
            IndexError,
            ValueError,
            ZeroDivisionError,
            YFException,
            requests.RequestException,
        ) as e:
            failed.append(f"{s}: {type(e).__name__}")
        time.sleep(sleep)
    return pd.DataFrame(rows), failed
