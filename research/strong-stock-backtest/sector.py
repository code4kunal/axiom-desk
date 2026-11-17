"""Sector rotation on NSE sector indices, used as the defensive sleeve of a stock-momentum book.

Pre-registered 2026-11-16, before any run (spec section 2, momentum block only):
  Sectors    14 NSE sector price indices (data/sectors.csv): bank, psubank, finserv, it, pharma,
             fmcg, auto, metal, realty, energy, infra, pse, consumption, mnc.
  Score      mean of z(63d), z(126d), z(252d) index return, z across the sector set on the
             signal day (excess over Nifty is a constant shift and cancels in z).
  Trend      close > SMA50 > SMA200 on the index.
  Safe pool  gilt and gold, 1/2 each when its 6-month return is positive, else that half liquid.
  Timing     first session of each month, signal at the prior close, fill at the rebalance
             day's close for indices and funds, open for stocks; NSE fees + 10 bps per side.
  Sector books: sect3 (top 3, 1/3 each, always in), sect3_trend (a slot failing Trend goes to
             the safe pool), sect3_etf_trend (only sectors whose ETF is listed with 20-day median
             traded value >= Rs 2 cr; empty or failed slots to the safe pool), sect_ew (control).
  Dropped after the first dev run: stocks restricted to the top 3 sectors (26.3% CAGR vs 41.6%
             for the same labelled universe unfiltered); see the attempt log.

Added 2026-11-16, before their run: stock core = nse_all L|M|S buckets (whole market, no sector
labels, so no survivorship from today's lists), top 20 by rotation.momentum_score, equal weight.
    lms|raw        always in stocks
    lms|safe       safe pool when Nifty 50 < 200-day SMA (control for the next two)
    lms|sectsafe   sect3_trend book when Nifty 50 < 200-day SMA
    lms70_sect30   70% stock core + 30% sect3_trend, every month
Added 2026-11-16, before their run: risk-off triggers that see a midcap bear, each switching the
stock core to the sect3_trend book (as lms|sectsafe):
    lms|mid        Nifty Midcap 50 (data/sectors.csv midcap50) closes below its 200-day SMA
    lms|breadth    under 50% of L|M|S names close above their own 200-day SMA
    lms|nifty_mid  Nifty 50 rule OR the midcap rule
Development 2016-2023; the 2024-2026 holdout is not run.

Added 2026-11-17, before their run. `python sector.py full` runs every book over 2016-01-01 to the
last session and reports dev (2016-2023) and holdout (2024 on) separately. This opens the holdout
for all books; the holdout verdict counts only for the two candidates named here before the run:
combo and lms|sectsafe. The others are shown for information.
    lowvol30      L bucket (~Nifty 100), 30 lowest 252-day volatility, weight 1/vol
                  (Nifty100 Low Volatility 30 method, price-only; no stock-weight cap)
    factor_blend  50% lms|raw + 50% lowvol30
    asset_trend   niftybees, juniorbees, gold, gilt, nasdaq100, sp500: each 1/6 while its close is
                  above its 200-day SMA on the signal day, else that 1/6 sits in liquid
    combo         1/3 lms|sectsafe + 1/3 lowvol30 + 1/3 asset_trend

Run: python sector.py        (dev only)
     python sector.py full   (2016 to the last session)
"""

import json
import sys

import pandas as pd
import run
from dip import DEV, size_bucket
from rotation import backtest, defensive_weights, momentum_score, sleeve_weights, summary

N, TOP = 3, 20
SAFE = ("gilt", "gold")
MIN_ETF_TV = 2e7


def sector_score(idx):
    def z(x):
        return x.sub(x.mean(axis=1), axis=0).div(x.std(axis=1), axis=0)

    return sum(z(idx / idx.shift(h) - 1) for h in (63, 126, 252)) / 3


def trend_ok(idx):
    s50, s200 = idx.rolling(50).mean(), idx.rolling(200).mean()
    return (idx > s50) & (s50 > s200)


def safe_weights(mom6, wt):
    return {k: wt * v for k, v in defensive_weights(mom6, len(SAFE), SAFE).items()}


def sector_targets(score, trend, allowed, mom6, n=N, gate=True):
    """Top n allowed sectors at 1/n; a failed-trend or empty slot goes to the safe pool."""
    pick = score[allowed].dropna().nlargest(n).index
    w = {f"sec_{k}": 1 / n for k in pick if trend[k] or not gate}
    for k, v in safe_weights(mom6, 1 - len(w) / n).items():
        w[k] = w.get(k, 0) + v
    return {k: v for k, v in w.items() if v > 1e-12}


def breadth(c, elig, n=200):
    """Share of eligible names closing above their own n-day SMA (names without an SMA skipped)."""
    sma = c.rolling(n).mean()
    has = elig & sma.notna()
    return ((c > sma) & has).sum(axis=1) / has.sum(axis=1).replace(0, float("nan"))


def lowvol_weights(vol, n=30):
    """n lowest-volatility names, weight proportional to 1/vol."""
    v = vol.dropna()
    v = v[v > 0].nsmallest(n)
    return (1 / v / (1 / v).sum()).to_dict()


def trend_weights(px, sma, keys):
    """Equal slot per asset while close > SMA; a failed slot goes to liquid."""
    w = {k: 1 / len(keys) for k in keys if px[k] > sma[k]}
    if len(w) < len(keys):
        w["liquid"] = 1 - len(w) / len(keys)
    return w


def mix(parts):
    """[(weight, {col: w})] -> one target dict."""
    out = {}
    for wt, d in parts:
        for k, v in d.items():
            out[k] = out.get(k, 0) + wt * v
    return out


TREND = ("niftybees", "juniorbees", "gold", "gilt", "nasdaq100", "sp500")


def main(market="nse_all", full=False):
    P = run.prepare(market)
    lms = P["ok"] & size_bucket(P).isin(["L", "M", "S"])
    cal = P["c"].index
    sec = pd.read_csv(run.DATA / "sectors.csv", index_col=0, parse_dates=True).reindex(cal).ffill()
    keys = [c[:-4] for c in sec.columns if c.endswith("_idx")]
    idx = sec[[f"{k}_idx" for k in keys]].set_axis(keys, axis=1)
    assets = pd.read_csv(run.DATA / "assets.csv", index_col=0, parse_dates=True)
    assets = assets.reindex(cal).ffill()
    extra = pd.concat([idx.add_prefix("sec_"), assets], axis=1)
    P["c"], P["o"] = pd.concat([P["c"], extra], axis=1), pd.concat([P["o"], extra], axis=1)
    mom6 = assets / assets.shift(126) - 1
    score, trend = sector_score(idx), trend_ok(idx)
    listed = sec[[f"{k}_etf" for k in keys]].to_numpy() == 1
    liquid = sec[[f"{k}_tv" for k in keys]].to_numpy() >= MIN_ETF_TV
    etf_ok = pd.DataFrame(listed & liquid, cal, keys)
    every = pd.Series(True, keys)
    stk = momentum_score(P["c"], lms)
    mid = sec["midcap50"]
    mid_on = mid >= mid.rolling(200).mean()
    wide_on = breadth(P["c"][lms.columns], lms) >= 0.5
    big = P["ok"] & (size_bucket(P) == "L")
    vol = P["c"][big.columns].pct_change(fill_method=None).rolling(252, min_periods=200).std()
    vol = vol.where(big)
    asma = assets.rolling(200).mean()

    def sect(sd, allowed=every, gate=True):
        return sector_targets(score.loc[sd], trend.loc[sd], allowed, mom6.loc[sd], gate=gate)

    def stocks(sd):
        return sleeve_weights([stk.loc[sd]], [1.0], [TOP])

    def risk_on(sd):
        return bool(P["regime"].at[sd])

    def lowvol(sd):
        return lowvol_weights(vol.loc[sd])

    def atrend(sd):
        return trend_weights(assets.loc[sd], asma.loc[sd], TREND)

    books = {
        "sect3": lambda sd: sect(sd, gate=False),
        "sect3_trend": sect,
        "sect3_etf_trend": lambda sd: sect(sd, etf_ok.loc[sd]),
        "sect_ew": lambda sd: {f"sec_{k}": 1 / len(keys) for k in keys},
        "lms|raw": stocks,
        "lms|safe": lambda sd: stocks(sd) if risk_on(sd) else safe_weights(mom6.loc[sd], 1.0),
        "lms|sectsafe": lambda sd: stocks(sd) if risk_on(sd) else sect(sd),
        "lms70_sect30": lambda sd: mix([(0.7, stocks(sd)), (0.3, sect(sd))]),
        "lms|mid": lambda sd: stocks(sd) if mid_on.at[sd] else sect(sd),
        "lms|breadth": lambda sd: stocks(sd) if wide_on.at[sd] else sect(sd),
        "lms|nifty_mid": lambda sd: stocks(sd) if risk_on(sd) and mid_on.at[sd] else sect(sd),
        "lowvol30": lowvol,
        "factor_blend": lambda sd: mix([(0.5, stocks(sd)), (0.5, lowvol(sd))]),
        "asset_trend": atrend,
    }
    books["combo"] = lambda sd: mix(
        [(1 / 3, books["lms|sectsafe"](sd)), (1 / 3, lowvol(sd)), (1 / 3, atrend(sd))]
    )
    a, z = pd.Timestamp(DEV[0]), pd.Timestamp(DEV[1])
    if full:
        z = cal[-1]
    res = {}
    for name, f in books.items():
        eq, per = backtest(P, [], a, z, targets=f)
        res[name] = summary(eq, per, P["bench"])
        if full:
            res[name] |= windows(eq)
    dev = cal[(cal >= a) & (cal <= z)]
    mo = dev.to_series().dt.month
    sig = [cal[cal.get_loc(d) - 1] for d in dev[mo.ne(mo.shift())]]
    res["months_holding"] = {
        k: pd.Series([w for d in sig for w in books[k](d)]).value_counts().to_dict()
        for k in ("sect3", "sect3_trend", "sect3_etf_trend")
    }
    res["risk_off_months"] = {
        "nifty": sum(not risk_on(d) for d in sig),
        "mid": sum(not mid_on.at[d] for d in sig),
        "breadth": sum(not wide_on.at[d] for d in sig),
        "nifty_or_mid": sum(not (risk_on(d) and mid_on.at[d]) for d in sig),
        "mid_off_2018_19": [
            str(d.date())[:7] for d in sig if 2018 <= d.year <= 2019 and not mid_on[d]
        ],
    }
    res["etf_investable_sectors_per_year"] = {
        str(y): sorted(etf_ok.loc[str(y)].any()[lambda x: x].index) for y in range(2016, 2024)
    }
    bq = P["bench"].loc[a:z]
    s = run.perf(bq)
    res["NIFTYBEES"] = {k: s[k] for k in ("cagr_pct", "max_dd_pct", "calmar", "sharpe_rf0")}
    res["NIFTYBEES"]["roll12m_win_pct"] = round(100 * (bq.pct_change(252).dropna() > 0).mean(), 1)
    if full:
        res["NIFTYBEES"] |= windows(bq)
    out = run.OUT / "sector"
    out.mkdir(parents=True, exist_ok=True)
    tag = "full" if full else "dev"
    (out / f"metrics_{tag}_{market}.json").write_text(json.dumps(res, indent=1, default=str))
    tab = {k: v for k, v in res.items() if isinstance(v, dict) and "cagr_pct" in v}
    print(pd.DataFrame(tab).T.to_string())
    for k in ("risk_off_months", "months_holding", "etf_investable_sectors_per_year"):
        print(k, res[k])


def windows(eq):
    """CAGR and max DD on dev (2016-2023) and holdout (2024 on), each rebased at its own start."""
    out = {}
    for tag, part in (("dev", eq.loc[: DEV[1]]), ("hold", eq.loc["2024-01-01":])):
        p = run.perf(part)
        out[f"{tag}_cagr"], out[f"{tag}_dd"] = p["cagr_pct"], p["max_dd_pct"]
    return out


if __name__ == "__main__":
    main(full=sys.argv[1:] == ["full"])
