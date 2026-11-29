"""Fetch Screener.in company pages (consolidated, falling back to standalone) into cache/.
One request every 3 s; pages already cached are skipped, so the run resumes after a stop.
Run: .venv/bin/python fetch.py
"""

import sys
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

HERE = Path(__file__).parent
CACHE = HERE / "cache"
UA = {"User-Agent": "Mozilla/5.0 (research backtest; 1 req/3s)"}


def has_annual(html):
    # Consolidated pages of companies without subsidiaries carry an empty P&L table.
    return 'id="profit-loss"' in html and "Net Profit" in html and html.count("Mar 20") >= 6


def get(url):
    for i in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=30)
        except requests.ConnectionError:  # ConnectTimeout included; a blip, back off and retry
            if i == 2:
                raise
            time.sleep(120 * (i + 1))
            continue
        if r.status_code == 429:
            time.sleep(60 * (i + 1))
            continue
        time.sleep(3)
        return r
    return r


def fetch_pages(symbols, cache=CACHE, max_age_days=None):
    """Fetch each symbol's page into cache; skip pages newer than max_age_days (None: any age)."""
    cache.mkdir(exist_ok=True)
    miss = []
    for n, s in enumerate(symbols):
        out = cache / f"{s}.html"
        if out.exists() and (
            max_age_days is None or time.time() - out.stat().st_mtime < max_age_days * 86400
        ):
            continue
        base = f"https://www.screener.in/company/{quote(s, safe='')}/"
        r = get(base + "consolidated/")
        html = r.text if r.status_code == 200 else ""
        kind = "C"
        if not has_annual(html):
            r = get(base)
            html, kind = (r.text if r.status_code == 200 else ""), "S"
        if not has_annual(html):
            miss.append((s, r.status_code))
            continue
        out.write_text(f"<!--kind:{kind}-->\n" + html)
        if n % 50 == 0:
            print(n, s, kind, flush=True)
    return miss


def main():
    tick = pd.read_csv(HERE / "universe.csv").ticker.str.removesuffix(".NS")
    miss = fetch_pages(tick)
    pd.DataFrame(miss, columns=["symbol", "status"]).to_csv(HERE / "fetch_missing.csv", index=False)
    print("done", len(tick), "missing", len(miss), file=sys.stderr)


if __name__ == "__main__":
    main()
