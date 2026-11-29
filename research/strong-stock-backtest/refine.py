"""Refined stock picks and exits for the whole-market momentum book.

Pre-registered 2026-11-17, before any run. Target (user): Calmar >= 1.75 and CAGR >= 2x NIFTYBEES
CAGR, in BOTH windows separately: dev 2016-2023 and 2024-01-01 to the last session. The 2024-26
window was already seen in the last round, so it is no longer a clean holdout; passing both
windows is the bar, and any passer still needs paper trading before it means anything.
Position win rate is reported, not gated (the user's latest target is Calmar and 2x Nifty).

Base     nse_all L|M|S buckets, rotation.momentum_score, top 20 equal weight, monthly
         (= lms|raw in sector.py).
Filter   (F) a name is eligible only if close > SMA200, close >= 75% of its 252-day high, and its
         252-day volatility is not in the top fifth of the eligible names that day.
Buffer   (B) a held name stays while its rank <= 40 and it is still eligible; the book is
         filled back to 20 from the best ranks.
Stop     (S) a held name whose close is below its own SMA100 is sold at the next open; its cash
         waits for the next rebalance; names below SMA100 are not eligible at rebalance.
Books    r_stop (S), r_filter (F), r_buffer (B), r_all (F+B+S),
         r_all_trend (r_all, but the asset_trend book from sector.py when Nifty 50 < SMA200),
         r_all_half (50% r_all + 50% asset_trend, every month).

Added 2026-11-17, before their run (volatility targeting, same gate):
  VT       at each rebalance, scale the stock picks by min(1, target / v), v = annualised std of
           the picks' equal-weight daily return over the prior 60 sessions; the rest goes to
           liquid. No intra-month rescaling.
  Books    v_all15 (r_all, target 15%), v_all12 (r_all, target 12%),
           v_half15 (50% v_all15 + 50% asset_trend).

Added 2026-11-17, before their run (fundamentals, same gate): fundamentals.py growth test
(3-year sales and net-profit CAGR > 15%, profitable, public 60 days after fiscal year end).
  Books    f_base (base momentum, eligible only if the growth test passes),
           f_all (r_all, eligible only if it passes), f_half (50% f_all + 50% asset_trend).
  Coverage the Screener cache holds the GARP session's universe (1,639 names that reached Rs 2 cr
           median traded value at least once since 2020); others never pass. That universe is
           chosen with hindsight (liquid since 2020), so f_* books carry extra survivorship.

Added 2026-11-17, before their run (regime-adaptive, same gate). The regime is read on each
monthly signal day from three observable facts, and each regime maps to a book by a fixed risk
ladder chosen from principle (momentum earns in calm uptrends and crashes in volatile
reversals), not from a search:
  trend    NIFTYBEES close > its 200-day SMA
  breadth  Nifty Midcap 50 close > its 200-day SMA
  stress   NIFTYBEES 20-day realised vol > its own 252-day median
  R1 calm bull      trend, breadth, no stress  -> 100% r_all (filter + buffer + stop)
  R2 mixed bull     trend, but no breadth or stress  -> 50% r_all + 50% asset_trend
  R3 calm bear      no trend, no stress  -> 100% asset_trend
  R4 stressed bear  no trend, stress  -> gold, gilt above their 200-day SMA, 1/2 each, rest liquid
  Books    g_regime (switch on the current label), g_regime_hold (switch only when the label is
           the same on two consecutive signal days, else keep the previous label).
  Reported per regime: months spent and the mean monthly return of r_all and asset_trend in it.

Added 2026-11-17, before any pre-2016 data was fetched (fresh holdout; 2024-26 is burned).
  ERA=early  the same code and parameters, untouched, on 2010-04-01 to 2015-12-31 (data from
           2006; NSE ETFs start 2009-01, so the regime inputs are warm by 2010-04). Gate: Calmar
           >= 1.75 and CAGR >= 2x NIFTYBEES CAGR in that one window. Every non-fundamentals book is
           run once and reported; f_* books are skipped (Screener annuals start FY2015, so no
           3-year growth exists before 2018). Liquid and gilt use the regular-plan NAVs (AMFI
           100851, 100369): direct plans start 2013. Nasdaq 100 (MON100) lists 2011-03; before
           that its trend slot is cash. Universe is today's NSE list: delisted names are missing,
           which flatters stock books more here than after 2016, so a pass is not trusted and a
           fail is decisive. No change to any rule after this run.

Run: python refine.py [book-name prefix]; ERA=early python refine.py
"""

import json
import sys

import pandas as pd
import run
from dip import DEV, size_bucket
from fundamentals import panel
from rotation import backtest, momentum_score, summary
from sector import TREND, mix, trend_weights

TOP, KEEP = 20, 40
CALMAR_MIN, NIFTY_MULT = 1.75, 2.0
WINDOWS = ((("early", None, None),) if run.ERA else
           (("dev", None, DEV[1]), ("hold", "2024-01-01", None)))  # fmt: skip
START = run.BT_START if run.ERA else DEV[0]


def buffer_pick(rank, prev, n=TOP, keep=KEEP):
    """Held names ranked <= keep stay; fill to n from the best ranks (rank NaN = ineligible)."""
    r = rank.dropna()
    stay = [k for k in prev if k in r.index and r[k] <= keep]
    fill = [k for k in r.sort_values().index if k not in stay]
    return stay + fill[: max(n - len(stay), 0)]


def strong_filter(c, base, sma_n=200, near_high=0.75, vol_cut=0.8):
    sma, hi = c.rolling(sma_n).mean(), c.rolling(252, min_periods=200).max()
    vol = c.pct_change(fill_method=None).rolling(252, min_periods=200).std()
    ok = base & (c > sma) & (c >= near_high * hi)
    return ok & (vol.where(ok).rank(axis=1, pct=True) <= vol_cut)


def vol_target(w, rets, target, n=60):
    """Scale stock weights w by min(1, target / ex-ante vol of their equal-weight basket)."""
    if not w:
        return {}
    v = rets[list(w)].tail(n).mean(axis=1).std() * 252**0.5
    k = min(1.0, target / v) if v > 0 else 1.0
    out = {name: k * x for name, x in w.items()}
    if k < 1:
        out["liquid"] = out.get("liquid", 0) + (1 - k) * sum(w.values())
    return out


def regime_label(trend, breadth, stress):
    if trend:
        return 1 if breadth and not stress else 2
    return 4 if stress else 3


def held_label(labels):
    """Hysteresis: adopt a new label only after it shows on two consecutive signal days."""
    out, cur = [], None
    for i, lab in enumerate(labels):
        if cur is None or (lab != cur and i > 0 and labels[i - 1] == lab):
            cur = lab
        out.append(cur)
    return out


def month_firsts(cal, start):
    d = cal[cal >= start]
    m = d.to_series().dt.month
    return d[m.ne(m.shift())]


def window_stats(eq, bench):
    out = {}
    for tag, lo, hi in WINDOWS:
        p, b = run.perf(eq.loc[lo:hi]), run.perf(bench.loc[lo:hi])
        cal = p["cagr_pct"] / abs(p["max_dd_pct"]) if p["max_dd_pct"] else float("nan")
        out |= {f"{tag}_cagr": p["cagr_pct"], f"{tag}_dd": p["max_dd_pct"],
                f"{tag}_calmar": round(cal, 2), f"{tag}_nifty": b["cagr_pct"],
                f"{tag}_pass": bool(cal >= CALMAR_MIN
                                    and p["cagr_pct"] >= NIFTY_MULT * b["cagr_pct"])}  # fmt: skip
    return out


def main(market="nse_all"):
    P = run.prepare(market)
    stocks = P["c"].columns
    lms = P["ok"] & size_bucket(P).isin(["L", "M", "S"])
    c = P["c"].ffill()
    below100 = c < c.rolling(100).mean()
    filt = strong_filter(c, lms)
    cal = P["c"].index
    assets = pd.read_csv(run.DATA / f"assets{run.SFX}.csv", index_col=0, parse_dates=True)
    assets = assets.reindex(cal).ffill()
    asma = assets.rolling(200).mean()
    P["c"], P["o"] = pd.concat([P["c"], assets], axis=1), pd.concat([P["o"], assets], axis=1)

    def ranker(elig):
        return momentum_score(P["c"], elig).rank(axis=1, ascending=False)

    ranks = {"base": ranker(lms), "f": ranker(filt), "s": ranker(lms & ~below100),
             "fs": ranker(filt & ~below100)}  # fmt: skip

    def book(rk, buffered):
        prev = []

        def f(sd):
            nonlocal prev
            row = ranks[rk].loc[sd]
            pick = buffer_pick(row, prev) if buffered else list(row.dropna().nsmallest(TOP).index)
            prev = pick
            return {k: 1 / len(pick) for k in pick} if pick else {}

        return f

    def atrend(sd):
        return trend_weights(assets.loc[sd], asma.loc[sd], TREND)

    stop = below100.reindex(columns=stocks)
    specs = {
        "r_base": (book("base", False), None),
        "r_stop": (book("s", False), stop),
        "r_filter": (book("f", False), None),
        "r_buffer": (book("base", True), None),
        "r_all": (book("fs", True), stop),
    }
    all_t = book("fs", True)
    all_h = book("fs", True)
    specs["r_all_trend"] = (lambda sd: all_t(sd) if P["regime"].at[sd] else atrend(sd), stop)
    specs["r_all_half"] = (lambda sd: mix([(0.5, all_h(sd)), (0.5, atrend(sd))]), stop)
    rets = c.pct_change(fill_method=None)
    v15, v12, vh = book("fs", True), book("fs", True), book("fs", True)

    def vt(f, target):
        return lambda sd: vol_target(f(sd), rets.loc[:sd], target)

    specs["v_all15"] = (vt(v15, 0.15), stop)
    specs["v_all12"] = (vt(v12, 0.12), stop)
    vh15 = vt(vh, 0.15)
    specs["v_half15"] = (lambda sd: mix([(0.5, vh15(sd)), (0.5, atrend(sd))]), stop)
    if not run.ERA:  # Screener annuals start FY2015: no 3-year growth test before 2018
        fund, have = panel(list(stocks), cal)
        print("fundamentals: pages", have, "of", len(stocks), flush=True)
        ranks["fb"] = ranker(lms & fund)
        ranks["ffs"] = ranker(filt & fund & ~below100)
        specs["f_base"] = (book("fb", False), None)
        specs["f_all"] = (book("ffs", True), stop)
        fh = book("ffs", True)
        specs["f_half"] = (lambda sd: mix([(0.5, fh(sd)), (0.5, atrend(sd))]), stop)
    nb = assets["niftybees"]
    vol20 = nb.pct_change().rolling(20).std()
    mid = pd.read_csv(run.DATA / f"sectors{run.SFX}.csv", index_col=0, parse_dates=True)["midcap50"]
    mid = mid.reindex(cal).ffill()
    up, wide = nb > nb.rolling(200).mean(), mid > mid.rolling(200).mean()
    stress = vol20 > vol20.rolling(252).median()
    label = pd.Series([regime_label(*x) for x in zip(up, wide, stress, strict=True)], cal)
    sig_days = [cal[cal.get_loc(d) - 1] for d in month_firsts(cal, pd.Timestamp(START))]
    held = dict(zip(sig_days, held_label([label[d] for d in sig_days]), strict=True))
    ladders = {}
    for name in ("g_regime", "g_regime_hold"):
        r1, r2 = book("fs", True), book("fs", True)
        ladders[name] = {
            1: r1,
            2: lambda sd, r2=r2: mix([(0.5, r2(sd)), (0.5, atrend(sd))]),
            3: atrend,
            4: lambda sd: trend_weights(assets.loc[sd], asma.loc[sd], ("gold", "gilt")),
        }
    specs["asset_only"] = (atrend, None)
    specs["g_regime"] = (lambda sd: ladders["g_regime"][label[sd]](sd), stop)
    specs["g_regime_hold"] = (lambda sd: ladders["g_regime_hold"][held[sd]](sd), stop)
    pick = sys.argv[1] if len(sys.argv) > 1 else ""
    a, z = pd.Timestamp(START), cal[-1]
    res, curves = {}, {}
    for name, (f, st) in specs.items():
        if not name.startswith(pick) and name not in ("r_all", "asset_only"):
            continue
        eq, per = backtest(P, [], a, z, targets=f, stop=st)
        res[name] = summary(eq, per, P["bench"]) | window_stats(eq, P["bench"].loc[a:z])
        curves[name] = eq
    out = run.OUT / "refine"
    out.mkdir(parents=True, exist_ok=True)
    met = out / f"metrics_full_{market}{run.SFX}.json"
    met.write_text(json.dumps(res, indent=1, default=str))
    cols = ["cagr_pct", "max_dd_pct", "calmar", "position_win_pct"] + [
        f"{t}_{k}" for t, _, _ in WINDOWS for k in ("cagr", "dd", "calmar", "nifty", "pass")
    ]
    print(pd.DataFrame(res).T[cols].to_string())
    mret = pd.DataFrame(curves).resample("ME").last().pct_change()
    lab_m = pd.Series({d: label[d] for d in sig_days}).resample("ME").last()
    # a label read on the last session of month M-1 governs month M
    by = mret.shift(-1).groupby(lab_m.reindex(mret.index)).mean().mul(100).round(2)
    win = lab_m.index.year >= 2024 if not run.ERA else lab_m.index.year > 0
    cnt = lab_m.groupby([win, lab_m]).size().unstack(fill_value=0)
    cnt.index = ["early months"] if run.ERA else ["dev months", "2024-26 months"]
    print("regime months:\n", cnt.to_string())
    print("mean monthly return % by regime:\n", by.to_string())
    res["regime_months"] = cnt.to_dict()
    daily = pd.DataFrame(curves).assign(label=label, nifty=P["bench"].reindex(cal))
    daily.loc[a:z].to_csv(out / f"curves_{pick or 'all'}{run.SFX}.csv", float_format="%.2f")


if __name__ == "__main__":
    main()
