"""Monthly paper-trading baskets for the frozen GARP rules (README variant 2 and garp_half).
Run after each month's last session: .venv/bin/python basket.py [--capital 1000000] [--no-refresh]
1. Downloads ~18 months of daily prices (yfinance) for every NSE EQ stock and the asset sleeve.
2. Keeps liquid names (same test as run.prepare: close >= 50, 20-day median traded value >= Rs 2 cr,
   >= 252 sessions of history) and refreshes their Screener pages into cache_live/ if older than 25
   days (the frozen backtest cache/ is never touched).
3. garp: every liquid name passing garp.screen_row on the as-of date, equal weight.
   half: 50% garp + 50% asset_trend (refine/sector trend_weights, unchanged).
4. Writes paper/<asof>_<book>.csv and appends the previous basket's return to paper/log.csv.
shortcut: returns are close-to-close from one as-of date to the next; the backtest filled at the
next open, so the log differs by one overnight move per rebalance.
"""

import argparse
import importlib
import sys
import time
from pathlib import Path

import bt
import fetch
import garp
import numpy as np
import pandas as pd
import yfinance as yf

HERE = Path(__file__).parent
PAPER = HERE / "paper"
LIVE = HERE / "cache_live"
run = bt.run  # bt puts the strong-stock engine on sys.path
ref = importlib.import_module("refine")
fa = importlib.import_module("fetch_assets")
NSE_ASSETS = {
    "niftybees": "NIFTYBEES.NS",
    "juniorbees": "JUNIORBEES.NS",
    "gold": "GOLDBEES.NS",
    "gilt": "LTGILTBEES.NS",
    "nasdaq100": "MON100.NS",
}
TRADE_AS = {
    **NSE_ASSETS,
    "sp500": "S&P 500 index fund (signal: S&P 500 x USDINR)",
    "liquid": "liquid fund (Nippon India Liquid, AMFI 118701)",
}


def sessions(close, now=None):
    """Usable sessions: drop days yfinance left mostly empty (one hole blanks every 20-day
    median) and today's bar before the 15:30 IST close (it would be an intraday print)."""
    keep = close.index[close.notna().mean(axis=1) > 0.5]
    now = now or pd.Timestamp.now(tz="Asia/Kolkata")
    if len(keep) and keep[-1].date() == now.date() and (now.hour, now.minute) < (15, 45):
        keep = keep[:-1]
    return keep


def prices(stocks, days=560):
    start = (pd.Timestamp.today() - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    syms = [*stocks, *NSE_ASSETS.values(), "^NSEI", "^GSPC", "USDINR=X"]
    raw = yf.download(syms, start=start, auto_adjust=False, progress=False, threads=True)
    for attempt in range(3):  # yfinance drops tickers when rate-limited (HTTP 429): retry them
        gone = [s for s in syms if raw["Close"][s].iloc[-10:].isna().all()]
        if not gone:
            break
        time.sleep(60 * (attempt + 1))
        for i in range(0, len(gone), 100):
            more = yf.download(gone[i : i + 100], start=start, auto_adjust=False, progress=False)
            for f in raw.columns.levels[0]:
                raw.loc[:, (f, gone[i : i + 100])] = more[f].reindex(raw.index)[gone[i : i + 100]]
    cal = sessions(raw["Close"][list(stocks)].reindex(raw["Close"]["^NSEI"].dropna().index))
    c, v = (raw[f].reindex(cal)[list(stocks)] for f in ("Close", "Volume"))
    nse = raw["Close"][list(NSE_ASSETS.values())].reindex(cal).ffill()
    assets = nse.rename(columns={s: k for k, s in NSE_ASSETS.items()})
    sp = (raw["Close"]["^GSPC"] * raw["Close"]["USDINR=X"].ffill()).ffill().shift(1)
    assets["sp500"] = sp.reindex(cal, method="ffill")  # US close prints after NSE: lag one session
    assets["liquid"] = fa.amfi(118701).reindex(cal, method="ffill")
    return c, v, fa.despike(assets)


def liquid(c, v):
    tv20 = (c * v).rolling(20, min_periods=20).median()
    seasoned = c.notna().cumsum() >= 252
    ok = c.notna() & (v > 0) & (c >= 50) & (tv20 >= 2e7) & seasoned
    return ok.iloc[-1]


def build(asof, fund, close, ok, assets, asma):
    """-> (garp weights, half weights, screen rows) on asof. close/ok/assets/asma are rows."""
    rows = []
    for tk, fd in fund.items():
        if not ok.get(tk, False) or np.isnan(close.get(tk, np.nan)):
            continue
        r = garp.screen_row(asof, fd["A"], fd["Q"], close[tk])
        if r:
            rows.append({"ticker": tk, **r})
    picks = [r["ticker"] for r in rows if r["pass"]]
    g = {t: 1 / len(picks) for t in picks}
    half = ref.mix([(0.5, g), (0.5, ref.trend_weights(assets, asma, ref.TREND))])
    return g, half, pd.DataFrame(rows)


def period_return(basket, px_now):
    """Weighted return of a saved basket (columns name, weight, price) at px_now (name -> price).
    A name with no price now (delisted, suspended) is counted flat and listed."""
    now = basket.name.map(px_now)
    missing = basket.name[now.isna()].tolist()
    r = (now.fillna(basket.price) / basket.price - 1) * basket.weight
    return float(r.sum()), missing


def page(sym):
    live = LIVE / f"{sym}.html"
    return live if live.exists() else HERE / "cache" / f"{sym}.html"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=1_000_000)
    ap.add_argument("--no-refresh", action="store_true")
    a = ap.parse_args()
    eq = pd.read_csv(run.DATA / "indices" / "EQUITY_L.csv")
    eq.columns = eq.columns.str.strip()
    stocks = [s + ".NS" for s in eq.loc[eq.SERIES.str.strip() == "EQ", "SYMBOL"]]
    c, v, assets = prices(stocks)
    if c.empty:
        sys.exit("no usable price sessions from yfinance (rate limit?); rerun later")
    asof = c.index[-1]
    gap = c.iloc[-5:].isna().all()
    if gap.mean() > 0.02:  # silent gaps drop liquid names from the basket: refuse to write one
        sys.exit(f"{int(gap.sum())} of {len(gap)} stocks have no price in the last 5 sessions "
                 "(yfinance rate limit?); rerun later")  # fmt: skip
    ok = liquid(c, v)
    names = [t.removesuffix(".NS") for t in ok[ok].index]
    if not a.no_refresh:
        miss = fetch.fetch_pages(names, LIVE, max_age_days=25)
        print("screener pages missing:", len(miss))
    fund = {s + ".NS": garp.parse(page(s).read_text()) for s in names if page(s).exists()}
    close = c.ffill().iloc[-1]
    asma = assets.rolling(200).mean().iloc[-1]
    g, half, screen = build(asof, fund, close, ok, assets.iloc[-1], asma)
    px_now = {**close.dropna().to_dict(), **assets.iloc[-1].dropna().to_dict()}
    PAPER.mkdir(exist_ok=True)
    log_rows = []
    for book, w in (("garp", g), ("half", half)):
        prev = sorted(PAPER.glob(f"*_{book}.csv"))
        if prev and not prev[-1].name.startswith(f"{asof:%Y-%m-%d}"):
            old = pd.read_csv(prev[-1])
            ret, missing = period_return(old, px_now)
            nb_then = float(old.nifty_then.iloc[0])
            log_rows.append(
                {
                    "from": prev[-1].name[:10],
                    "to": f"{asof:%Y-%m-%d}",
                    "book": book,
                    "ret_pct": round(100 * ret, 2),
                    "niftybees_pct": round(100 * (px_now["niftybees"] / nb_then - 1), 2),
                    "names": len(old),
                    "missing": " ".join(missing),
                }
            )
        out = pd.DataFrame({"name": list(w), "weight": list(w.values())})
        out["price"] = out.name.map(px_now)
        out["trade_as"] = out.name.map(lambda n: TRADE_AS.get(n, n.removesuffix(".NS")))
        out["shares"] = np.floor(a.capital * out.weight / out.price)
        out["nifty_then"] = px_now["niftybees"]
        out = out.sort_values("weight", ascending=False)
        out.to_csv(PAPER / f"{asof:%Y-%m-%d}_{book}.csv", index=False)
    if log_rows:
        log = PAPER / "log.csv"
        pd.DataFrame(log_rows).to_csv(log, mode="a", header=not log.exists(), index=False)
    screen.to_csv(PAPER / f"{asof:%Y-%m-%d}_screen.csv", index=False)
    print(f"as of {asof.date()}: {int(ok.sum())} liquid, {len(fund)} with pages, {len(g)} picks")
    sleeve = {k: round(x, 3) for k, x in half.items() if not k.endswith(".NS")}
    print("half: assets", sleeve, "stocks", round(sum(half.values()) - sum(sleeve.values()), 3))
    for r in log_rows:
        print("logged", r)


if __name__ == "__main__":
    main()
