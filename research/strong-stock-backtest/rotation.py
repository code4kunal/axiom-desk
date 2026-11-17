"""Monthly momentum rotation inside a user-chosen index universe (NSE, daily).

Pre-registered 2026-11-16, before any run:
  Universe   liquid names (run.prepare "india" ok) in one size bucket or a union of buckets:
             L = top 100 by 20-day median traded value (~Nifty 100), M = 101-250 (~Midcap 150),
             S = the rest of the Nifty 500 (~Smallcap 250); also N50 = today's Nifty 50 list.
  Score      Nifty200-Momentum-30 style: 0.5 z(6m return / 1y vol) + 0.5 z(12m return / 1y vol),
             z taken across the universe on the signal day.
  Portfolio  first session of each month, signal at the prior close, trade at the open; top 20,
             equal weight, cash only, NSE fees + 10 bps slippage per side.
  Regime     variant "reg": hold cash when the Nifty 50 closes below its 200-day SMA on the
             signal day; variant "raw": always invested.
Blends (added 2026-11-16, before their run): L/M/S sleeves at 50/30/20, 34/33/33 and 20/40/40,
             each sleeve holding its own top 10, rebalanced to the sleeve weights monthly.
Liquidity     india_2cr market: 20-day median traded value >= Rs 2 cr.
Risk-off (added 2026-11-16, before its run): mode "def" holds defensive_weights() over
             data/assets.csv (gilt, gold, silver, Nasdaq 100, S&P 500 INR, Hang Seng; rest liquid)
             instead of cash; "cash" keeps cash; "raw" has no market filter.
Universe      nse_all: every NSE EQ stock, sized by rank across the whole market.
Development 2016-2023. The 2024-2026 holdout is not run here.

Run: python rotation.py
"""

import json

import numpy as np
import pandas as pd
import run
from dip import DEV, size_bucket

TOP = 20
DIVERSIFIERS = ("gilt", "gold", "silver", "nasdaq100", "sp500", "hangseng")


def defensive_weights(mom6, n=3, pool=DIVERSIFIERS):
    """Risk-off book: top n of pool with a positive 6-month return, 1/n each; rest liquid."""
    pick = mom6.reindex(pool).dropna()
    pick = pick[pick > 0].nlargest(n)
    w = {k: 1 / n for k in pick.index}
    if len(pick) < n:
        w["liquid"] = 1 - len(pick) / n
    return w


def momentum_score(c, elig=None):
    """Cross-sectional score; momentum uses full history, z only across names in elig that day."""
    r = c.pct_change(fill_method=None)
    vol = r.rolling(252, min_periods=200).std().replace(0, np.nan) * np.sqrt(252)  # frozen quotes

    def z(x):
        return x.sub(x.mean(axis=1), axis=0).div(x.std(axis=1), axis=0)

    m6, m12 = (c / c.shift(126) - 1) / vol, (c / c.shift(252) - 1) / vol
    if elig is not None:
        m6, m12 = m6.where(elig), m12.where(elig)
    return 0.5 * z(m6) + 0.5 * z(m12)


def sleeve_weights(rows, weights, tops):
    """Target portfolio weights: each sleeve splits its weight equally over its top names."""
    w = {}
    for row, wt, n in zip(rows, weights, tops, strict=True):
        pick = row.dropna().nlargest(n).index
        for k in pick:
            w[k] = w.get(k, 0.0) + wt / len(pick)
    return w


def backtest(P, sleeves, start, end, regime=True, defend=None, targets=None, stop=None):
    """sleeves: [(eligibility mask, portfolio weight, names held)]; rebalanced monthly.

    defend: 6-month momentum of the asset columns; when given, risk-off months hold
    defensive_weights() instead of cash.
    targets: callable(signal day) -> {column: weight}; replaces sleeves and regime when given.
    stop: bool frame; a held name flagged True at a close is sold at the next open, between
    rebalances, and its cash waits for the next rebalance.
    """
    cfg = run.MARKETS["india"]
    c, o = P["c"].ffill(), P["o"]
    scores = [momentum_score(P["c"], m) for m, _, _ in sleeves]
    dates = c.index[(c.index >= start) & (c.index <= end)]
    month = dates.to_series().dt.month
    first = set(dates[month.ne(month.shift())])
    cash, sh, basis, curve, periods = run.CAPITAL, {}, {}, [], []
    for d in dates:
        if d in first:
            sd = c.index[c.index.get_loc(d) - 1]
            px = o.loc[d].fillna(c.loc[sd])
            if targets is not None:
                w = targets(sd)
            else:
                rows = [s.loc[sd] for s in scores]
                w = sleeve_weights(rows, [x[1] for x in sleeves], [x[2] for x in sleeves])
                if regime and not P["regime"].at[sd]:
                    w = {} if defend is None else defensive_weights(defend.loc[sd])
            eq = cash + sum(n * px[k] for k, n in sh.items())
            periods += [px[k] / basis[k] - 1 for k in sh]
            dn = {k: np.floor(eq * w.get(k, 0) / px[k]) - sh.get(k, 0) for k in set(sh) | set(w)}
            for k in sorted(dn, key=dn.get):  # sells first, so buys can use the freed cash
                n = dn[k]
                if n > 0:
                    n = min(n, np.floor(cash / (px[k] * (1 + cfg["slip"]) * 1.002)))
                    v = n * px[k] * (1 + cfg["slip"])
                    cash -= v + cfg["fees"]("buy", v)
                elif n < 0:
                    v = -n * px[k] * (1 - cfg["slip"])
                    cash += v - cfg["fees"]("sell", v)
                sh[k] = sh.get(k, 0) + n
                basis[k] = px[k]
                if sh[k] == 0:
                    del sh[k], basis[k]
        elif stop is not None:
            pd_ = c.index[c.index.get_loc(d) - 1]
            for k in [k for k in sh if k in stop.columns and stop.at[pd_, k]]:
                px_k = o.at[d, k] if pd.notna(o.at[d, k]) else c.at[pd_, k]
                periods.append(px_k / basis[k] - 1)
                v = sh[k] * px_k * (1 - cfg["slip"])
                cash += v - cfg["fees"]("sell", v)
                del sh[k], basis[k]
        curve.append(cash + sum(n * c.at[d, k] for k, n in sh.items()))
    return pd.Series(curve, index=dates), np.array(periods)


def summary(eq, per, bench):
    s = run.perf(eq, bench)
    mo = eq.resample("ME").last().pct_change().dropna()
    keep = ("cagr_pct", "max_dd_pct", "dd_peak", "dd_trough", "calmar", "sharpe_rf0", "beta")
    return {
        **{k: s[k] for k in keep},
        "vol_pct": round(100 * eq.pct_change().std() * np.sqrt(252), 1),
        "position_win_pct": round(100 * (per > 0).mean(), 1) if len(per) else None,
        "month_win_pct": round(100 * (mo > 0).mean(), 1),
        "roll12m_win_pct": round(100 * (eq.pct_change(252).dropna() > 0).mean(), 1),
    }


def main(market="nse_all"):
    P = run.prepare(market)
    b = size_bucket(P)
    ok = P["ok"]
    L, M, S = ok & (b == "L"), ok & (b == "M"), ok & (b == "S")
    assets = pd.read_csv(run.DATA / "assets.csv", index_col=0, parse_dates=True)
    assets = assets.reindex(P["c"].index).ffill()
    P["c"] = pd.concat([P["c"], assets], axis=1)
    P["o"] = pd.concat([P["o"], assets], axis=1)  # NAV / close fills: no intraday open needed
    defend = assets / assets.shift(126) - 1
    lists = {}
    for k in ("nifty100", "niftymidcap150", "niftysmallcap250", "nifty500"):
        syms = pd.read_csv(run.DATA / "indices" / f"ind_{k}list.csv")["Symbol"] + ".NS"
        lists[k] = ok & ok.columns.isin(syms)
    books = {
        "L": [(L, 1.0, TOP)],
        "M": [(M, 1.0, TOP)],
        "S": [(S, 1.0, TOP)],
        "LMS": [(L | M | S, 1.0, TOP)],
        **{f"today_{k}": [(m, 1.0, TOP)] for k, m in lists.items()},
        "blend_50_30_20": [(L, 0.5, 10), (M, 0.3, 10), (S, 0.2, 10)],
        "blend_34_33_33": [(L, 0.34, 10), (M, 0.33, 10), (S, 0.33, 10)],
        "blend_20_40_40": [(L, 0.2, 10), (M, 0.4, 10), (S, 0.4, 10)],
    }
    res = {f"names_{y}": {k: int(m.loc[f"{y}-06"].iloc[0].sum()) for k, m in (("L", L), ("M", M),
           ("S", S))} for y in (2016, 2019, 2023)}  # fmt: skip
    modes = {"cash": dict(regime=True), "def": dict(regime=True, defend=defend),
             "raw": dict(regime=False)}  # fmt: skip
    a, z = pd.Timestamp(DEV[0]), pd.Timestamp(DEV[1])
    for name, sleeves in books.items():
        for mode, kw in modes.items():
            if mode == "def" and name.startswith("today_"):
                continue
            eq, per = backtest(P, sleeves, a, z, **kw)
            res[f"{name}|{mode}"] = summary(eq, per, P["bench"])
    bq = P["bench"].loc[DEV[0] : DEV[1]]
    s = run.perf(bq)
    res["NIFTYBEES"] = {k: s[k] for k in ("cagr_pct", "max_dd_pct", "calmar", "sharpe_rf0")}
    res["NIFTYBEES"]["vol_pct"] = round(100 * bq.pct_change().std() * np.sqrt(252), 1)
    out = run.OUT / "rotation"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"metrics_dev_{market}.json").write_text(json.dumps(res, indent=1, default=str))
    print({k: v for k, v in res.items() if not isinstance(v, dict)})
    print(pd.DataFrame({k: v for k, v in res.items() if isinstance(v, dict)}).T.to_string())


if __name__ == "__main__":
    main()
