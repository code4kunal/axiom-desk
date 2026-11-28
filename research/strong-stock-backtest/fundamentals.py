"""Point-in-time annual fundamentals from cached Screener.in company pages.

Pages are read (never fetched or written) from the GARP worktree cache, which its own session
fetches with a 3-second throttle: FUND_CACHE, or the default path below. parse() is copied from
that session's garp.py (2026-11-17) so a later change there cannot move these results silently.

Pre-registered 2026-11-17, before any fundamentals were read here:
  Growth   on each day, take the latest fiscal year whose numbers are public (period end + 60
           days, the SEBI deadline for audited annual results). Pass if 3-year sales CAGR > 15%,
           net profit > 0 three years earlier and now, and 3-year net-profit CAGR > 15%.
  Stale    a pass lapses 15 months after that fiscal year became public (no newer year filed).
  Missing  a stock with no cached page never passes.
Screener shows restated, not as-first-reported, numbers: a small look-ahead that is UNVERIFIED.
"""

import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

FUND_CACHE = Path(
    os.environ.get(
        "FUND_CACHE",
        "/Users/kunalsaxena/Desktop/axiom-desk/.claude/worktrees/"
        "garp-screener-backtest-3fc2d0/research/garp/cache",
    )
)
LAG_DAYS, STALE_SESSIONS, MIN_GROWTH = 60, 315, 0.15


def _num(s):
    s = s.replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return np.nan


def parse_annual(html):
    """Annual P&L -> DataFrame indexed by fiscal year end, columns sales, np."""
    t = BeautifulSoup(html, "html.parser").select_one("section#profit-loss table")
    if t is None:
        return pd.DataFrame(columns=["sales", "np"])
    heads = [th.get_text(strip=True) for th in t.select("thead th")][1:]
    rows = {}
    for i, tr in enumerate(t.select("tbody tr")):
        cells = [td.get_text(" ", strip=True) for td in tr.select("td")]
        name = cells[0].replace("+", "").strip()
        if i == 0:
            rows["sales"] = cells[1:]  # first row: Sales, or Revenue for lenders
        elif name == "Net Profit":
            rows["np"] = cells[1:]
    keep = [j for j, h in enumerate(heads) if re.fullmatch(r"[A-Z][a-z]{2} \d{4}", h)]
    idx = pd.to_datetime([heads[j] for j in keep], format="%b %Y") + pd.offsets.MonthEnd(0)
    df = pd.DataFrame(
        {k: [_num(v[j]) if j < len(v) else np.nan for j in keep] for k, v in rows.items()},
        index=idx,
    ).reindex(columns=["sales", "np"])
    return df.sort_index()


def growth_pass(a):
    """Per fiscal year: the pre-registered growth test, True/False."""
    s3, n3 = a["sales"].shift(3), a["np"].shift(3)
    sg = (a["sales"] / s3) ** (1 / 3) - 1
    ng = (a["np"] / n3) ** (1 / 3) - 1
    return (s3 > 0) & (sg > MIN_GROWTH) & (n3 > 0) & (a["np"] > 0) & (ng > MIN_GROWTH)


def daily_pass(a, cal):
    """Growth pass as of each session in cal, public from period end + LAG_DAYS, then stale."""
    if a.empty:
        return pd.Series(False, index=cal)
    g = growth_pass(a)
    g.index = g.index + pd.Timedelta(days=LAG_DAYS)
    pos = cal.searchsorted(g.index)  # first session on or after the public date
    s = pd.Series(np.nan, index=cal, dtype=object)
    for p, v in zip(pos, g.to_numpy(), strict=True):
        if p < len(cal):
            s.iloc[p] = bool(v)
    return s.ffill(limit=STALE_SESSIONS).fillna(False).astype(bool)


def panel(tickers, cal, cache=FUND_CACHE):
    """Daily pass/fail for each ticker ('X.NS'); missing pages are False. Also returns coverage."""
    out, have = {}, 0
    for t in tickers:
        f = cache / f"{t.removesuffix('.NS')}.html"
        if f.exists():
            have += 1
            out[t] = daily_pass(parse_annual(f.read_text()), cal)
        else:
            out[t] = pd.Series(False, index=cal)
    return pd.DataFrame(out), have
