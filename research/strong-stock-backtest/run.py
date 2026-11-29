"""HVRP strong-stock + sector-rotation backtest. Usage: python run.py [india|us ...]

Downloads daily bars from yfinance (cached under data/cache/), builds point-in-time
eligibility, sector ranks and RS ranks, scans each stock with hvrp.scan_stock, runs a
long-only portfolio with costs, and writes results/<market>/.
"""

import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf
from hvrp import Params, scan_stock
from matplotlib.figure import Figure

ROOT = Path(__file__).parent
DATA, OUT = ROOT / "data", ROOT / "results"
START, BT_START, END = "2014-01-01", "2016-01-01", "2026-11-14"
ERA = os.environ.get("ERA", "")  # "early": 2006-2015 fresh holdout with its own data files
if ERA == "early":
    START, BT_START, END = "2006-01-01", "2010-04-01", "2016-01-01"
SFX = f"_{ERA}" if ERA else ""
CAPITAL = 10_000_000.0


def india_fees(side, value):
    # NSE delivery, zero-brokerage broker. Rates UNVERIFIED (2024-25 schedules, from memory).
    exch, sebi = 0.0000297 * value, 0.000001 * value
    gst = 0.18 * (exch + sebi)
    if side == "buy":
        return 0.001 * value + 0.00015 * value + exch + sebi + gst  # STT + stamp duty
    return 0.001 * value + exch + sebi + gst + 16.0  # STT + flat DP charge per sell


def us_fees(side, value):
    return 0.0000278 * value if side == "sell" else 0.0  # SEC fee rate UNVERIFIED


MARKETS = {
    "india": dict(
        bench="NIFTYBEES.NS",
        index="^NSEI",
        min_px=50.0,
        min_tv=1e8,
        slip=0.0010,
        fees=india_fees,
        ccy="INR",
    ),
    "us": dict(
        bench="SPY", index="SPY", min_px=10.0, min_tv=20e6, slip=0.0005, fees=us_fees, ccy="USD"
    ),
}
# Nifty 50 names only, 2021-2024. RS and sector ranks still use the whole Nifty 500 cross-section.
MARKETS["nifty50"] = dict(
    MARKETS["india"], data="india", only="nifty50.csv", bt=("2021-01-01", "2024-12-31")
)
# Same, but no fixed target: hold until a close below the 10-day DEMA (exit next open) or the stop.
MARKETS["nifty50_dema"] = dict(MARKETS["nifty50"], exit="dema")
# Whole Nifty 500 with a looser liquidity floor: 20-day median traded value >= Rs 2 cr.
MARKETS["india_2cr"] = dict(MARKETS["india"], data="india", min_tv=2e7)
# All NSE EQ stocks, Rs 2 cr liquidity: lets size ranks run across the whole market, not one list.
MARKETS["nse_all"] = dict(MARKETS["india"], min_tv=2e7)


# ---------------------------------------------------------------- data


def universe(market):
    """(yf tickers, sector map, point-in-time membership frame or None)."""
    if market == "nse_all":  # every EQ-series stock listed on NSE today (still misses delistings)
        u = pd.read_csv(DATA / "indices" / "EQUITY_L.csv", skipinitialspace=True)
        u.columns = u.columns.str.strip()
        tick = [s + ".NS" for s in u.loc[u["SERIES"] == "EQ", "SYMBOL"]]
        n500 = pd.read_csv(DATA / "nifty500.csv")
        sec = dict(zip(n500["Symbol"] + ".NS", n500["Industry"], strict=True))
        return tick, {t: sec.get(t, "Unknown") for t in tick}, None
    if market == "india":
        u = pd.read_csv(DATA / "nifty500.csv")
        u = u[u["Series"] == "EQ"]
        tick = [s + ".NS" for s in u["Symbol"]]
        return tick, dict(zip(tick, u["Industry"], strict=True)), None
    h = pd.read_csv(DATA / "sp500_history.csv", parse_dates=["date"]).sort_values("date")
    h = h[h["date"] <= END]
    prior = h[h["date"] <= START].tail(1)
    h = pd.concat([prior, h[h["date"] > START]])
    rows = {
        d: [t.replace(".", "-") for t in s.split(",")]
        for d, s in zip(h["date"], h["tickers"], strict=True)
    }
    tick = sorted({t for ts in rows.values() for t in ts})
    mem = pd.DataFrame(False, index=pd.DatetimeIndex(list(rows)), columns=tick)
    for d, ts in rows.items():
        mem.loc[d, ts] = True
    return tick, us_sectors(tick), mem


def us_sectors(tick):
    path = DATA / "us_sectors.csv"
    if path.exists():
        return pd.read_csv(path).set_index("ticker")["sector"].fillna("Unknown").to_dict()

    def one(t):
        try:
            return t, yf.Ticker(t).info.get("sector") or "Unknown"
        except Exception as exc:  # delisted symbols raise; record why, keep going
            print(f"sector lookup failed {t}: {type(exc).__name__}", file=sys.stderr)
            return t, "Unknown"

    with ThreadPoolExecutor(8) as ex:
        sec = dict(ex.map(one, tick))
    pd.Series(sec, name="sector").rename_axis("ticker").to_csv(path)
    return sec


def load(market):
    cache = DATA / "cache" / f"{market}{SFX}.pkl"
    if cache.exists():
        return pd.read_pickle(cache)
    cfg = MARKETS[market]
    tick, sectors, mem = universe(market)
    syms = sorted(set(tick) | {cfg["bench"], cfg["index"]})
    raw = yf.download(syms, start=START, end=END, auto_adjust=False, progress=False, threads=True)
    fields = ("Open", "High", "Low", "Close", "Adj Close", "Volume")
    px = {f: raw[f].reindex(columns=syms) for f in fields}
    d = {"px": px, "tick": tick, "sectors": sectors, "mem": mem}
    cache.parent.mkdir(exist_ok=True)
    pd.to_pickle(d, cache)
    return d


# ---------------------------------------------------------------- cross-section


def zs(s):
    sd = s.std()
    return (s - s.mean()) / sd if sd > 0 else s * 0.0


def sector_rank(c, tv20, ok, sectors, idx, top_n=3, min_members=5):
    """Daily frame: rank (1 = best) of the stock's sector at the latest month-end before t."""
    ret = c.pct_change(fill_method=None).where(ok.shift(1, fill_value=False))
    w = tv20.shift(1).where(ret.notna())
    above50 = (c > c.rolling(50).mean()).astype(float).where(ok)
    groups = defaultdict(list)
    for t in c.columns:
        groups[sectors.get(t, "Unknown")].append(t)
    groups.pop("Unknown", None)
    lv, ew63, cw63, br, n_ok, top3 = {}, {}, {}, {}, {}, {}
    for g, cols in groups.items():
        r = ret[cols]
        ew = r.mean(axis=1).fillna(0)
        cw = ((r * w[cols]).sum(axis=1) / w[cols].sum(axis=1)).fillna(0)
        lv[g] = (1 + ew).cumprod()
        ew63[g] = lv[g].pct_change(63)
        cw63[g] = (1 + cw).cumprod().pct_change(63)
        br[g] = above50[cols].mean(axis=1)
        n_ok[g] = ok[cols].sum(axis=1)
        share = tv20[cols].where(ok[cols])
        top3[g] = share.apply(lambda row: row.nlargest(3).sum(), axis=1) / share.sum(axis=1)
    lv, n_ok, ew63, cw63, br, top3 = map(pd.DataFrame, (lv, n_ok, ew63, cw63, br, top3))
    me = c.index.to_series().groupby(c.index.to_period("M")).max()
    rank = {}
    for d in me:
        live = n_ok.loc[d] >= min_members
        if live.sum() < top_n + 2 or c.index.get_loc(d) < 252:
            continue
        g = live[live].index
        ex = [
            lv.loc[d, g] / lv[g].shift(h).loc[d] - 1 - (idx.loc[d] / idx.shift(h).loc[d] - 1)
            for h in (63, 126, 252)
        ]
        mom = sum(zs(x) for x in ex) / 3
        part = zs(br.loc[d, g]) + zs(ew63.loc[d, g] - cw63.loc[d, g])
        crowd = zs(lv.loc[d, g] / lv[g].rolling(200).mean().loc[d] - 1) + zs(top3.loc[d, g])
        score = (zs(mom) + part - crowd) / 3
        rank[d] = list(score.sort_values(ascending=False).index)
    sec_rank = pd.DataFrame(np.nan, index=c.index, columns=c.columns)
    sec_of = pd.Series({t: sectors.get(t, "Unknown") for t in c.columns})
    ds = sorted(rank)
    for a, b in zip(ds, [*ds[1:], None], strict=True):
        span = (c.index > a) if b is None else ((c.index > a) & (c.index <= b))
        pos = sec_of.map({g: i + 1 for i, g in enumerate(rank[a])})
        sec_rank.loc[span, pos.index] = pos.to_numpy()
    return sec_rank, {str(d.date()): v[:top_n] for d, v in rank.items()}


def clean(px):
    """Drop isolated bad prints: a close < 0.6x or > 1/0.6x its centered 5-bar median.

    shortcut: the centered median peeks 2 bars ahead to decide only whether a print is bad;
    a vendor feed with corrected prints is the upgrade.
    """
    c = px["Close"]
    ratio = c / c.rolling(5, center=True, min_periods=3).median()
    bad = (ratio < 0.6) | (ratio > 1 / 0.6)
    return {f: v.mask(bad) for f, v in px.items()}, int(bad.sum().sum())


def prepare(market):
    cfg = MARKETS[market]
    d = load(cfg.get("data", market))
    end = cfg.get("bt", (None, END))[1]
    px, n_bad = clean({f: v.loc[:end] for f, v in d["px"].items()})  # no bar after the window
    tick = [t for t in d["tick"] if t in px["Close"].columns]
    o, h, low, c, v = (px[f][tick] for f in ("Open", "High", "Low", "Close", "Volume"))
    have = c.notna() & o.notna() & h.notna() & low.notna() & v.notna()
    tv20 = (c * v).rolling(20, min_periods=20).median()
    seasoned = have.cumsum() >= 252
    ok = have & (c >= cfg["min_px"]) & (tv20 >= cfg["min_tv"]) & seasoned & (v > 0)
    if d["mem"] is not None:
        mem = d["mem"].reindex(c.index, method="ffill").reindex(columns=tick)
        ok &= mem.fillna(False).astype(bool)
    idx = px["Close"][cfg["index"]].ffill()
    ir = {hh: (idx / idx.shift(hh)).to_numpy()[:, None] for hh in (63, 126)}
    rk = {hh: (c / c.shift(hh) - ir[hh]).where(ok).rank(axis=1, pct=True) for hh in (63, 126)}
    rs_rank = (0.5 * rk[126] + 0.5 * rk[63]).rank(axis=1, pct=True)
    sec_rank, sec_hist = sector_rank(c, tv20, ok, d["sectors"], idx)
    return dict(
        o=o,
        h=h,
        l=low,
        c=c,
        v=v,
        ok=ok,
        idx=idx,
        rs_rank=rs_rank,
        sec_rank=sec_rank,
        regime=idx > idx.rolling(200).mean(),
        sig20=c.pct_change(fill_method=None).rolling(20).std(),
        tv20=tv20,
        sectors=d["sectors"],
        sec_hist=sec_hist,
        bench=px["Adj Close"][cfg["bench"]].ffill(),
        mem=d["mem"],
        tick=[t for t in tick if t in only] if (only := _only(cfg)) else tick,
        n_bad=n_bad,
    )


def _only(cfg):
    if "only" not in cfg:
        return None
    return {s + ".NS" for s in pd.read_csv(DATA / cfg["only"])["Symbol"]}


KEEP = ("entry", "stop", "tp1", "tp2", "val", "level", "sl", "sh", "retr", "pos_poc", "rr", "rs_pb")


def scan_all(P, params, funnel=None):
    rows = []
    for t in P["tick"]:
        m = P["c"][t].notna() & P["o"][t].notna() & P["h"][t].notna() & P["l"][t].notna()
        if m.sum() < 300:
            continue
        dates = P["c"].index[m]
        arr = [P[f][t][m].to_numpy(float) for f in ("o", "h", "l", "c", "v")]
        ok = P["ok"][t][m].to_numpy(bool)
        f = {}
        found = scan_stock(*arr, P["idx"].loc[dates].to_numpy(), ok, params, f)
        if funnel is not None:
            for k, v in f.items():
                funnel[k] = funnel.get(k, 0) + len(v)
        for cd in found:
            sd = dates[cd["t"]]
            rows.append(
                {
                    "ticker": t,
                    "sector": P["sectors"].get(t, "Unknown"),
                    "signal_date": sd,
                    "entry_date": dates[cd["e"]],
                    **{k: cd[k] for k in KEEP},
                    "rs_rank": P["rs_rank"].at[sd, t],
                    "sector_rank": P["sec_rank"].at[sd, t],
                    "sector_ok": bool(P["sec_rank"].at[sd, t] <= 3),
                    "regime_ok": bool(P["regime"].at[sd]),
                    "sig20": P["sig20"].at[sd, t],
                    "adv20": P["tv20"].at[sd, t],
                    "exits": [(dates[b], f, px, why) for b, f, px, why in cd["exits"]],
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- portfolio


def simulate(
    P,
    cands,
    cfg,
    *,
    sector_gate=True,
    sector_n=3,
    regime_gate=True,
    rs_gate=True,
    cost_mult=1.0,
    max_pos=8,
    risk=0.005,
    cap_pos=0.20,
    cap_sec=0.35,
    cap_liq=0.02,
    k_imp=0.5,
):
    c = P["c"].ffill()
    dates = c.index[c.index >= BT_START]
    sel = cands[cands["entry_date"] >= BT_START] if len(cands) else cands
    if len(sel):
        if rs_gate:
            sel = sel[sel["rs_rank"] >= 0.70]
        if sector_gate:
            sel = sel[sel["sector_rank"] <= sector_n]
        if regime_gate:
            sel = sel[sel["regime_ok"]]
    by_day = (
        {d: g.sort_values("rs_rank", ascending=False) for d, g in sel.groupby("entry_date")}
        if len(sel)
        else {}
    )
    cash, eq_prev, open_, trades, traded = CAPITAL, CAPITAL, {}, [], 0.0
    curve, invested = [], []

    def slip(row, value):
        imp = k_imp * np.nan_to_num(row["sig20"]) * np.sqrt(value / max(row["adv20"], 1.0))
        return cost_mult * (cfg["slip"] + imp)

    def fees(side, value):
        return cost_mult * cfg["fees"](side, value)

    for d in dates:
        for _, row in by_day.get(d, pd.DataFrame()).iterrows():
            t = row["ticker"]
            if t in open_ or len(open_) >= max_pos:
                continue
            per = row["entry"] - row["stop"] + 0.001 * row["entry"]
            sec_val = sum(
                p["qty"] * c.at[d, k]
                for k, p in open_.items()
                if p["row"]["sector"] == row["sector"]
            )
            qty = min(
                np.floor(eq_prev * risk / per),
                np.floor(cap_pos * eq_prev / row["entry"]),
                np.floor(cap_liq * row["adv20"] / row["entry"]),
                np.floor(max(cap_sec * eq_prev - sec_val, 0) / row["entry"]),
            )
            fill = row["entry"] * (1 + slip(row, qty * row["entry"]))
            qty = min(qty, np.floor(cash / (fill * 1.002)))  # no margin; 0.2% fee headroom
            if qty < 1:
                continue
            cost = qty * fill + fees("buy", qty * fill)
            cash -= cost
            traded += qty * fill
            open_[t] = {
                "row": row,
                "qty": qty,
                "q0": qty,
                "fill": fill,
                "cost": cost,
                "proceeds": 0.0,
                "legs": [],
            }
        for t in list(open_):
            p = open_[t]
            for _, frac, px, why in (x for x in p["row"]["exits"] if x[0] == d):
                if why == "open_at_end" and d == dates[-1]:
                    continue  # still held on the last session: marked below, not a closed trade
                partial = why in ("tp1", "tp2")
                q = min(p["qty"], np.round(frac * p["q0"])) if partial else p["qty"]
                if q <= 0:
                    continue
                f = px * (1 - slip(p["row"], q * px))
                net = q * f - fees("sell", q * f)
                cash += net
                traded += q * f
                p["qty"] -= q
                p["proceeds"] += net
                p["legs"].append(f"{d.date()}:{why}:{q:.0f}@{f:.2f}")
            if p["qty"] <= 0:
                r = p["row"]
                pnl = p["proceeds"] - p["cost"]
                trades.append(
                    {
                        "ticker": t,
                        "sector": r["sector"],
                        "signal_date": r["signal_date"].date(),
                        "entry_date": r["entry_date"].date(),
                        "exit_date": d.date(),
                        "entry_fill": round(p["fill"], 4),
                        "qty": p["q0"],
                        "stop": round(r["stop"], 4),
                        "tp1": round(r["tp1"], 4),
                        "tp2": round(r["tp2"], 4),
                        "rr_plan": round(r["rr"], 2),
                        "pnl": round(pnl, 2),
                        "ret_pct": round(100 * pnl / p["cost"], 3),
                        "r_mult": round(pnl / (p["q0"] * (r["entry"] - r["stop"])), 3),
                        "days": int(np.busday_count(r["entry_date"].date(), d.date())),
                        "exit_reason": p["legs"][-1].split(":")[1],
                        "legs": " ".join(p["legs"]),
                    }
                )
                del open_[t]
        pos_val = sum(p["qty"] * c.at[d, t] for t, p in open_.items())
        eq_prev = cash + pos_val
        curve.append(eq_prev)
        invested.append(pos_val)
    for t, p in open_.items():  # still open at the end: marked to market, not counted as closed
        trades.append(
            {
                "ticker": t,
                "sector": p["row"]["sector"],
                "signal_date": p["row"]["signal_date"].date(),
                "entry_date": p["row"]["entry_date"].date(),
                "exit_date": None,
                "entry_fill": round(p["fill"], 4),
                "qty": p["q0"],
                "pnl": round(p["proceeds"] + p["qty"] * c[t].iloc[-1] - p["cost"], 2),
                "exit_reason": "open_mark",
                "legs": " ".join(p["legs"]),
            }
        )
    eq = pd.Series(curve, index=dates)
    return eq, pd.Series(invested, index=dates), pd.DataFrame(trades), traded


# ---------------------------------------------------------------- metrics


def dd_stats(eq):
    dd = eq / eq.cummax() - 1
    trough = dd.idxmin()
    pk = eq.loc[:trough].iloc[::-1].idxmax()  # last session at the peak
    rec = eq.loc[trough:][eq.loc[trough:] >= eq.loc[pk]]
    end = rec.index[0] if len(rec) else None
    under = (dd < 0).astype(int)
    return {
        "max_dd_pct": round(100 * dd.min(), 2),
        "dd_peak": str(pk.date()),
        "dd_trough": str(trough.date()),
        "dd_recovered": str(end.date()) if end is not None else "not recovered",
        "dd_duration_sessions": int(((eq.index >= pk) & (eq.index <= (end or eq.index[-1]))).sum()),
        "longest_underwater_sessions": int(under.groupby((under == 0).cumsum()).sum().max()),
    }


def perf(eq, bench=None):
    r = eq.pct_change().dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1
    down = np.sqrt((np.minimum(r, 0) ** 2).mean())
    m = {
        "start": str(eq.index[0].date()),
        "end": str(eq.index[-1].date()),
        "total_return_pct": round(100 * (eq.iloc[-1] / eq.iloc[0] - 1), 2),
        "cagr_pct": round(100 * cagr, 2),
        "sharpe_rf0": round(r.mean() / r.std() * np.sqrt(252), 3) if r.std() > 0 else None,
        "sortino_rf0": round(r.mean() / down * np.sqrt(252), 3) if down > 0 else None,
        **dd_stats(eq),
    }
    m["calmar"] = round(cagr / abs(m["max_dd_pct"] / 100), 3) if m["max_dd_pct"] else None
    if bench is not None:
        x = pd.concat([r, bench.reindex(eq.index).pct_change(fill_method=None)], axis=1).dropna()
        beta, a = np.polyfit(x.iloc[:, 1], x.iloc[:, 0], 1)
        m["beta"] = round(beta, 3)
        m["alpha_ann_pct"] = round(100 * a * 252, 2)
    return m


def trade_stats(tr):
    done = tr[tr["exit_reason"] != "open_mark"] if len(tr) else tr
    if not len(done):
        return {"trades": 0}
    w, lo = done[done["pnl"] > 0], done[done["pnl"] <= 0]
    return {
        "trades": len(done),
        "win_rate_pct": round(100 * len(w) / len(done), 2),
        "profit_factor": round(w["pnl"].sum() / -lo["pnl"].sum(), 3) if len(lo) else None,
        "avg_win_pct": round(w["ret_pct"].mean(), 3) if len(w) else None,
        "avg_loss_pct": round(lo["ret_pct"].mean(), 3) if len(lo) else None,
        "avg_win_ccy": round(w["pnl"].mean(), 2) if len(w) else None,
        "avg_loss_ccy": round(lo["pnl"].mean(), 2) if len(lo) else None,
        "avg_r": round(done["r_mult"].mean(), 3),
        "median_days": float(done["days"].median()),
        "exit_reasons": done["exit_reason"].value_counts().to_dict(),
        "still_open_at_end": int((tr["exit_reason"] == "open_mark").sum()),
    }


def year_ret(s, y):
    prev = s[s.index.year < y]
    g = s[s.index.year == y]
    return g.iloc[-1] / (prev.iloc[-1] if len(prev) else g.iloc[0]) - 1


def report(P, eq, inv, tr, traded):
    b = P["bench"].reindex(eq.index)
    bench_eq = CAPITAL * b / b.iloc[0]
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    m = {
        "strategy": perf(eq, bench_eq),
        "benchmark_buy_hold": perf(bench_eq),
        **trade_stats(tr),
        "exposure_avg_pct": round(100 * (inv / eq).mean(), 2),
        "days_invested_pct": round(100 * (inv > 0).mean(), 2),
        "turnover_x_per_year": round(traded / 2 / eq.mean() / yrs, 2),
    }
    cut = eq.index[int(len(eq) * 0.8)]
    for name, mask in (("first_80pct", eq.index < cut), ("last_20pct", eq.index >= cut)):
        m[name] = perf(eq[mask], bench_eq[mask])
        m[name]["benchmark_cagr_pct"] = perf(bench_eq[mask])["cagr_pct"]
    closed = tr[tr["exit_reason"] != "open_mark"] if len(tr) else tr
    years = []
    for y in sorted(set(eq.index.year)):
        g = eq[eq.index.year == y]
        ty = closed[pd.to_datetime(closed["exit_date"]).dt.year == y] if len(closed) else closed
        years.append(
            {
                "year": y,
                "strategy_pct": round(100 * year_ret(eq, y), 2),
                "benchmark_pct": round(100 * year_ret(bench_eq, y), 2),
                "max_dd_pct": round(100 * (g / g.cummax() - 1).min(), 2),
                "trades_closed": len(ty),
                "win_rate_pct": round(100 * (ty["pnl"] > 0).mean(), 1) if len(ty) else None,
                "exposure_pct": round(100 * (inv[g.index] / g).mean(), 1),
            }
        )
    return m, pd.DataFrame(years), bench_eq


def plot(market, eq, bench_eq, ccy, path):
    fig = Figure(figsize=(10, 6.5))
    a, b = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    a.plot(eq.index, eq / CAPITAL, color="#1f6feb", lw=1.6, label="HVRP strong-stock (net)")
    a.plot(
        bench_eq.index,
        bench_eq / CAPITAL,
        color="#d9822b",
        lw=1.3,
        label=f"{MARKETS[market]['bench']} buy-and-hold (total return)",
    )
    a.set_yscale("log")
    a.set_ylabel(f"Growth of 1 {ccy} (log)")
    a.legend(loc="upper left", frameon=False)
    a.grid(alpha=0.25)
    a.set_title(
        f"{market.upper()}: HVRP strong-stock vs benchmark, "
        f"{eq.index[0].date()} to {eq.index[-1].date()}"
    )
    for s, col in ((eq, "#1f6feb"), (bench_eq, "#d9822b")):
        dd = 100 * (s / s.cummax() - 1)
        b.fill_between(dd.index, dd, 0, color=col, alpha=0.35, lw=0)
    b.set_ylabel("Drawdown %")
    b.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(path, dpi=130)


def coverage(market, P):
    cov = {
        "tickers_requested": len(_only(MARKETS[market]) or load(market)["tick"]),
        "tickers_with_data": int(P["c"][P["tick"]].notna().any().sum()),
    }
    if P["mem"] is not None:
        mem = P["mem"].reindex(P["c"].index, method="ffill").fillna(False).astype(bool)
        mem = mem[mem.index >= BT_START]
        have = P["c"].reindex(index=mem.index, columns=mem.columns).notna()
        cov["member_days_with_price_pct"] = round(
            100 * (mem & have).sum().sum() / mem.sum().sum(), 2
        )
    return cov


def event_stats(cs, cfg, bench):
    """Every setup as an equal-weight event, independent of portfolio capacity."""
    if not len(cs):
        return {"events": 0}
    end = bench.index[-1]
    held = np.array([ex[-1][3] == "open_at_end" and ex[-1][0] >= end for ex in cs["exits"]])
    cs = cs[~held]  # still open on the last session: no realised outcome yet
    if not len(cs):
        return {"events": 0, "still_open_at_end": int(held.sum())}
    rt = (cfg["fees"]("buy", 1e6) + cfg["fees"]("sell", 1e6)) / 1e6 + 2 * cfg["slip"]
    gross = np.array([sum(f * px for _, f, px, _ in ex) for ex in cs["exits"]]) / cs["entry"] - 1
    net = gross - rt
    r_mult = net * cs["entry"] / (cs["entry"] - cs["stop"])
    last = [ex[-1][0] for ex in cs["exits"]]
    b0 = bench.reindex(cs["entry_date"], method="ffill").to_numpy()
    b1 = bench.reindex(last, method="ffill").to_numpy()
    excess = net - (b1 / b0 - 1)
    pos, neg = net[net > 0].sum(), -net[net <= 0].sum()
    return {
        "events": len(cs),
        "still_open_at_end": int(held.sum()),
        "win_rate_pct": round(100 * (net > 0).mean(), 1),
        "mean_net_pct": round(100 * net.mean(), 2),
        "median_net_pct": round(100 * np.median(net), 2),
        "profit_factor": round(pos / neg, 3) if neg > 0 else None,
        "mean_r": round(float(np.mean(r_mult)), 3),
        "mean_excess_vs_bench_pct": round(100 * np.nanmean(excess), 2),
        "median_hold_sessions": float(
            np.median(
                [len(pd.bdate_range(a, b)) for a, b in zip(cs["entry_date"], last, strict=True)]
            )
        ),
    }


def full_report(market, P, cands, cfg, out, **kw):
    out.mkdir(parents=True, exist_ok=True)
    eq, inv, tr, traded = simulate(P, cands, cfg, **kw)
    m, years, bench_eq = report(P, eq, inv, tr, traded)
    m["portfolio_settings"] = kw
    (out / "metrics.json").write_text(json.dumps(m, indent=2, default=str))
    years.to_csv(out / "per_year.csv", index=False)
    tr.to_csv(out / "trades.csv", index=False)
    eq.rename("equity").to_frame().assign(benchmark=bench_eq, invested=inv).round(2).to_csv(
        out / "equity.csv"
    )
    plot(market, eq, bench_eq, cfg["ccy"], out / "equity_curve.png")
    return m, eq


def main(markets):
    global BT_START  # shortcut: per-market window via a module global; pass it down if reused
    for market in markets:
        cfg = MARKETS[market]
        BT_START = cfg.get("bt", ("2016-01-01",))[0]
        out = OUT / market
        out.mkdir(parents=True, exist_ok=True)
        P = prepare(market)
        # the DEMA exit has no fixed target, so the TP1-based R:R gate does not apply
        base = Params(exit="dema", rr_min=0.0) if cfg.get("exit") == "dema" else Params()
        funnel = {}
        cands = scan_all(P, base, funnel)
        no_rr = scan_all(P, replace(base, rr_min=0.0))
        if len(cands):
            g = cands[cands["entry_date"] >= BT_START]
            funnel["9_entry_after_bt_start"] = len(g)
            g = g[g["rs_rank"] >= 0.70]
            funnel["10_rs_top30pct"] = len(g)
            g = g[g["sector_ok"]]
            funnel["11_sector_top3"] = len(g)
            funnel["12_regime_index_above_sma200"] = int(g["regime_ok"].sum())
        cands.drop(columns="exits").to_csv(out / "signals_primary.csv", index=False)
        no_rr.drop(columns="exits").to_csv(out / "signals_no_rr_gate.csv", index=False)
        summary = {
            "coverage": {**coverage(market, P), "bad_prints_removed": P["n_bad"]},
            "setup_funnel_primary": dict(
                sorted(funnel.items(), key=lambda kv: int(kv[0].split("_")[0]))
            ),
            "sector_top3_by_month": P["sec_hist"],
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
        _, eq = full_report(market, P, cands, cfg, out / "primary")
        full_report(market, P, no_rr, cfg, out / "relaxed", sector_n=5)
        # event study: each gate added in turn, all setups equal-weight, no capacity limit
        ev = no_rr[no_rr["entry_date"] >= BT_START]
        cut = eq.index[int(len(eq) * 0.8)]
        stages = [
            ("all fillable setups (no R:R gate)", ev),
            ("+ R:R >= 1.5", ev[ev["rr"] >= 1.5]),
            ("+ RS top 30%", ev[(ev["rr"] >= 1.5) & (ev["rs_rank"] >= 0.7)]),
            ("no R:R, + RS top 30%", ev[ev["rs_rank"] >= 0.7]),
            ("no R:R, RS, sector top 5", ev[(ev["rs_rank"] >= 0.7) & (ev["sector_rank"] <= 5)]),
            (
                "relaxed: no R:R, RS, sector top 5, regime",
                ev[(ev["rs_rank"] >= 0.7) & (ev["sector_rank"] <= 5) & ev["regime_ok"]],
            ),
        ]
        rows = []
        for name, g in stages:
            for part, gg in (
                ("all", g),
                ("first_80pct", g[g["entry_date"] < cut]),
                ("last_20pct", g[g["entry_date"] >= cut]),
            ):
                rows.append({"stage": name, "period": part, **event_stats(gg, cfg, P["bench"])})
        pd.DataFrame(rows).to_csv(out / "event_study.csv", index=False)
        # trial ledger: every variant is reported; none is selected after the fact
        variants = {
            "primary": (cands, {}),
            "relaxed": (no_rr, {"sector_n": 5}),
            "no_sector_gate": (cands, {"sector_gate": False}),
            "no_regime_gate": (cands, {"regime_gate": False}),
            "no_rs_gate": (cands, {"rs_gate": False}),
            "costs_x2": (cands, {"cost_mult": 2.0}),
            "relaxed_costs_x2": (no_rr, {"sector_n": 5, "cost_mult": 2.0}),
            "no_rr_gate": (no_rr, {}),
            "reclaim_vah": (scan_all(P, replace(base, level="vah")), {}),
            "poc_upper_third": (scan_all(P, replace(base, poc_pos=0.667)), {}),
        }
        ledger = []
        for name, (cs, kw) in variants.items():
            e2, i2, t2, _ = simulate(P, cs, cfg, **kw)
            s2, ts = perf(e2), trade_stats(t2)
            ledger.append(
                {
                    "variant": name,
                    "cagr_pct": s2["cagr_pct"],
                    "total_return_pct": s2["total_return_pct"],
                    "max_dd_pct": s2["max_dd_pct"],
                    "sharpe": s2["sharpe_rf0"],
                    "trades": ts["trades"],
                    "win_rate_pct": ts.get("win_rate_pct"),
                    "profit_factor": ts.get("profit_factor"),
                    "exposure_pct": round(100 * (i2 / e2).mean(), 2),
                }
            )
        pd.DataFrame(ledger).to_csv(out / "variants.csv", index=False)
        print(market, "done")


if __name__ == "__main__":
    main(sys.argv[1:] or ["india", "us"])
