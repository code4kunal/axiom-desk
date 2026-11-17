"""Parse cached Screener pages and evaluate the GARP screen point-in-time. Rules: README.md."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

HERE = Path(__file__).parent
LAG = {"A": 60, "Q": 45}  # days after period end before the numbers are treated as public


def _num(s):
    s = s.replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return np.nan


def parse(html):
    """-> {"A": df, "Q": df} with index period_end and columns sales, np, eps, avail."""
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for key, sec in (("A", "profit-loss"), ("Q", "quarters")):
        t = soup.select_one(f"section#{sec} table")
        if t is None:
            out[key] = pd.DataFrame(columns=["sales", "np", "eps", "avail"])
            continue
        heads = [th.get_text(strip=True) for th in t.select("thead th")][1:]
        rows = {}
        for i, tr in enumerate(t.select("tbody tr")):
            cells = [td.get_text(" ", strip=True) for td in tr.select("td")]
            name = cells[0].replace("+", "").strip()
            if i == 0:
                rows["sales"] = cells[1:]  # first row: Sales, or Revenue for lenders
            elif name == "Net Profit":
                rows["np"] = cells[1:]
            elif name == "EPS in Rs":
                rows["eps"] = cells[1:]
        keep = [j for j, h in enumerate(heads) if re.fullmatch(r"[A-Z][a-z]{2} \d{4}", h)]
        idx = pd.to_datetime([heads[j] for j in keep], format="%b %Y") + pd.offsets.MonthEnd(0)
        df = pd.DataFrame(
            {k: [_num(v[j]) if j < len(v) else np.nan for j in keep] for k, v in rows.items()},
            index=idx,
        ).reindex(columns=["sales", "np", "eps"])
        df["avail"] = df.index + pd.Timedelta(days=LAG[key])
        out[key] = df.sort_index()
    out["A"]["eps_adj"] = split_adjust(out["A"])
    return out


def split_adjust(a):
    """EPS in today's share terms: a jump of >= 1.4x in implied shares (np/eps) is a split or bonus.
    shortcut: dilution under 1.4x a year is left in, so EPS growth matches Screener's own figure."""
    sh = (a.np / a.eps).where((a.np > 0) & (a.eps > 0))
    r = (sh / sh.shift(1)).fillna(1.0)
    step = r.where(r >= 1.4, 1.0)
    later = step[::-1].cumprod()[::-1].shift(-1).fillna(1.0)  # product of jumps after each year
    return a.eps / later


def cagr(new, old, years):
    return (new / old) ** (1 / years) - 1 if old > 0 and new > 0 else np.nan


def screen_row(d, A, Q, price):
    """GARP flags for one stock on date d, using only rows public by d. Returns dict or None."""
    a = A[A.avail <= d].dropna(subset=["sales", "np", "eps"])
    if len(a) < 6:
        return None  # 5Y growth needs FY and FY-5
    q = Q[Q.avail <= d].dropna(subset=["sales", "np"])
    fy, f1, f3, f5 = a.iloc[-1], a.iloc[-2], a.iloc[-4], a.iloc[-6]
    ttm = len(q) >= 4
    sales = q.sales.iloc[-4:].sum() if ttm else fy.sales
    np_now = q.np.iloc[-4:].sum() if ttm else fy.np
    if len(q) >= 8 and ttm:
        prev = q.sales.iloc[-8:-4].sum()
        g1 = q.sales.iloc[-4:].sum() / prev - 1 if prev > 0 else np.nan
    else:
        g1 = fy.sales / f1.sales - 1 if f1.sales > 0 else np.nan
    # np in Rs crore, eps in Rs: shares = np*1e7/eps, so mcap in crore = price * np / eps
    mcap = price * fy.np / fy.eps_adj if fy.np > 0 and fy.eps_adj > 0 else np.nan
    e3 = cagr(fy.eps_adj, f3.eps_adj, 3)
    pe = mcap / np_now if np_now > 0 else np.nan
    peg = pe / (100 * e3) if e3 and e3 > 0 else np.nan
    qtr = q.np.iloc[-1] > q.np.iloc[-4] if len(q) >= 4 else fy.np > f1.np
    r = {
        "mcap": mcap,
        "sales": sales,
        "peg": peg,
        "g1": g1,
        "s3": cagr(fy.sales, f3.sales, 3),
        "s5": cagr(fy.sales, f5.sales, 5),
        "e3": e3,
        "e5": cagr(fy.eps_adj, f5.eps_adj, 5),
        "qtr": bool(qtr),
    }
    r["pass"] = bool(
        r["mcap"] > 1000
        and r["sales"] > 1000
        and 0 < r["peg"] < 2
        and r["g1"] > 0.15
        and r["s3"] > 0.15
        and r["s5"] > 0.15
        and r["e3"] > 0.15
        and r["e5"] > 0.15
        and r["qtr"]
    )  # NaN comparisons are False, so missing data fails the screen
    return r


def load_all():
    data = {}
    for f in sorted((HERE / "cache").glob("*.html")):
        data[f.stem + ".NS"] = parse(f.read_text())
    return data


def screen_panel(data, close, dates):
    """-> DataFrame index dates, columns tickers, bool pass; plus long table of metrics."""
    rows = []
    for tk, fd in data.items():
        if tk not in close.columns:
            continue
        for d in dates:
            px = close.at[d, tk]
            if np.isnan(px):
                continue
            r = screen_row(d, fd["A"], fd["Q"], px)
            if r:
                rows.append({"date": d, "ticker": tk, **r})
    long = pd.DataFrame(rows)
    panel = long.pivot(index="date", columns="ticker", values="pass").reindex(dates)
    return panel.fillna(False).astype(bool), long
