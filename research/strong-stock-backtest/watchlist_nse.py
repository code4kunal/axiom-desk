"""NSE (current Nifty 500), 2021-2025: the cream watchlist, its tightest rule, and the
return of each watchlist trade until the first close below the 10-day DEMA.

A watchlist setup is one (stock, swing low, swing high). It "lists" on the first day in
the window where every watchlist rule holds; no entry trigger is required. The trade buys
the next open and sells the next open after the first close below DEMA-10 (no stop, no
target). A second version waits for the first close above DEMA-10 within 10 sessions of
listing and buys the next open.

Run: python watchlist_nse.py [--hourly] [--no-pullback] [FROM TO]
  --hourly       build POC/VAL from 1h bars between the swing-low and swing-high dates
                 (data/cache/india_1h.pkl from fetch_hourly.py; starts 2023-11-30)
  --no-pullback  drop the 38.2-61.8% retracement rule
  --hourly-universe  daily profile, but only setups the --hourly run can see
"""

import sys

import numpy as np
import pandas as pd
import run
from hvrp import Params, atr14, dema, pivot_lows, strong_start_trade, volume_profile

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
W0, W1 = map(pd.Timestamp, ARGS or ["2021-01-01", "2025-12-31"])
HOURLY, NO_PB = "--hourly" in sys.argv, "--no-pullback" in sys.argv
SAME = HOURLY or "--hourly-universe" in sys.argv  # daily run limited to setups the 1h run sees
TAG = (
    ("_1h" if HOURLY else "_d1hu" if SAME else "")
    + ("_nopb" if NO_PB else "")
    + (f"_{W0.year}_{W1.year}" if ARGS else "")
)
RULES = (
    ["poc_upper40", "val_defended", "vol_contraction"]
    if NO_PB
    else ["poc_upper40", "retr_38_62", "val_defended", "vol_contraction"]
)
EXTRA = ["rs_top30", "sector_top5", "regime"]
RT_COST = 0.0025  # India delivery round trip incl. 10 bps slippage per side, approx (UNVERIFIED)


def main():
    P = run.prepare("india")
    p = Params()
    H = pd.read_pickle(run.DATA / "cache" / "india_1h.pkl") if SAME else None
    q15 = run.DATA / "cache" / "india_15m.pkl"
    Q = pd.read_pickle(q15) if SAME and q15.exists() else None
    print(f"window {W0.date()}..{W1.date()}  profile {'1h' if HOURLY else 'daily'}  rules {RULES}")
    days = P["c"].index[(P["c"].index >= W0) & (P["c"].index <= W1)]
    setups, daily = {}, []  # (tk, s, j) -> info; daily rows for watchlist size
    for tk in P["tick"]:
        m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
        if m.sum() < 300:
            continue
        dates = P["c"].index[m]
        op, hi, lo, cl, vol = (P[f][tk][m].to_numpy(float) for f in ("o", "h", "l", "c", "v"))
        ok = P["ok"][tk][m].to_numpy(bool)
        tv = cl * vol
        piv_idx = np.flatnonzero(pivot_lows(lo, p.k))
        dm = dema(cl, 10)
        prof = {}
        if SAME:
            hm = H["Close"][tk].notna() & (H["Volume"][tk] > 0) if tk in H["Close"] else None
            if hm is None or not hm.any():
                continue
            hh = {f: H[f][tk][hm].to_numpy(float) for f in ("High", "Low", "Close", "Volume")}
            hday = H["Close"].index[hm].normalize()
            ohlc = ("Open", "High", "Low", "Close")
            hp = pd.DataFrame({f: H[f][tk] for f in ohlc}).dropna()
            byday = {d: g.to_numpy(float) for d, g in hp.groupby(hp.index.normalize())}
            hb = [byday.get(d) for d in dates]
            hb15 = [None] * len(dates)
            if Q is not None and tk in Q["Close"]:
                qp = pd.DataFrame({f: Q[f][tk] for f in ohlc}).dropna()
                qd = {d: g.to_numpy(float) for d, g in qp.groupby(qp.index.normalize())}
                hb15 = [qd.get(d) for d in dates]
            atr = atr14(hi, lo, cl)
        for t in range(p.min_bars, len(cl)):
            if not (W0 <= dates[t] <= W1) or not ok[t]:
                continue
            w0 = t - p.pb_bars[1]
            j = w0 + int(np.argmax(hi[w0 : t + 1]))
            if t - j < p.pb_bars[0]:
                continue
            cand = piv_idx[(piv_idx >= j - p.adv_bars[1]) & (piv_idx <= j - p.adv_bars[0])]
            if not len(cand):
                continue
            s = int(cand[np.argmin(lo[cand])])
            if lo[s] > lo[s : j + 1].min() or hi[j] < hi[s : t + 1].max():
                continue
            sh, sl = hi[j], lo[s]
            rng = sh - sl
            if rng / sl < p.adv_min:
                continue
            if (s, j) not in prof:
                if SAME and dates[s] < hday[0]:
                    prof[(s, j)] = None  # advance starts before the hourly history
                elif not HOURLY:
                    prof[(s, j)] = volume_profile(
                        hi[s : j + 1], lo[s : j + 1], cl[s : j + 1], vol[s : j + 1], p.bins, p.va
                    )
                else:
                    a, b = hday.searchsorted(dates[s]), hday.searchsorted(dates[j], "right")
                    prof[(s, j)] = volume_profile(
                        *(hh[f][a:b] for f in ("High", "Low", "Close", "Volume")), p.bins, p.va
                    )
            pr = prof[(s, j)]
            if pr is None:
                continue
            r = (sh - lo[j + 1 : t + 1].min()) / rng
            g = {
                "poc_upper40": (pr["poc"] - sl) / rng >= p.poc_pos,
                **({} if NO_PB else {"retr_38_62": p.retr[0] <= r <= p.retr[1]}),
                "val_defended": (cl[j + 1 : t + 1] < pr["val"]).sum() <= p.max_below,
                "vol_contraction": tv[j + 1 : t + 1].mean() / tv[s : j + 1].mean() <= p.contraction,
            }
            d = dates[t]
            x = {
                "rs_top30": P["rs_rank"].at[d, tk] >= 0.7,
                "sector_top5": P["sec_rank"].at[d, tk] <= 5,
                "regime": bool(P["regime"].at[d]),
            }
            key = (tk, s, j)
            st = setups.setdefault(
                key, {"tk": tk, "pass_any": set(), "drop_one": set(), "list_t": None}
            )
            npass = sum(g.values())
            for k in RULES:  # this rule alone fails while the other three hold
                if npass == len(RULES) - 1 and not g[k]:
                    st["drop_one"].add(k)
            for i in range(len(RULES) + 1):  # funnel: first i rules all hold on some day
                if all(g[k] for k in RULES[:i]):
                    st["pass_any"].add(i)
            if npass == len(RULES):
                daily.append({"date": d, "tk": tk, **x})
                if st["list_t"] is None:
                    st["list_t"] = t
                    st.update(x)
                    st["trade"] = _trade(op, cl, dm, t, dates)
                    up = [b for b in range(t, min(t + 11, len(cl) - 1)) if cl[b] > dm[b]]
                    st["trade_up"] = _trade(op, cl, dm, up[0], dates) if up else None
                    if SAME:
                        for key, strict in (("ss", False), ("ss_strict", True)):
                            st[key] = {
                                hz: _ss(op, lo, cl, hb, t, hz, dates, strict) for hz in HORIZONS
                            }
                        for mode in STOP_MODES:
                            for key, bars, n in (("ss1h", hb, 1), ("ss15", hb15, 4)):
                                st[f"{key}_{mode}"] = {
                                    hz: _ss(op, lo, cl, bars, t, hz, dates, False, mode, atr, n)
                                    for hz in HORIZONS
                                }
    _report(setups, pd.DataFrame(daily), days)


HORIZONS = (None, 5, 10, 20)  # None: stop only, marked at the last close if never stopped


STOP_MODES = ("entry_bar", "session_low", "prior_day_low", "atr")


def _ss(op, lo, cl, hb, t, horizon, dates, strict=False, mode="entry_bar", atr=None, n=1):
    """Strong-start entry within 10 sessions of listing (see hvrp.strong_start_trade)."""
    tr = strong_start_trade(op, lo, cl, hb, t, 10, horizon, strict, mode, atr, n)
    if tr is None:
        return None
    risk = tr["entry"] - tr["stop"]
    return {
        "signal_date": dates[t],
        "entry_date": dates[tr["e"]],
        "exit_date": dates[tr["x"]],
        "sessions": tr["x"] - tr["e"],
        "entry": tr["entry"],
        "stop": tr["stop"],
        "exit": tr["exit"],
        "reason": tr["reason"],
        "risk_pct": 100 * risk / tr["entry"],
        "ret_pct": 100 * (tr["exit"] / tr["entry"] - 1),
        "r_mult": (tr["exit"] - tr["entry"]) / risk if risk > 0 else np.nan,
    }


def _trade(op, cl, dm, t, dates):
    """Buy open t+1; sell next open after the first close below DEMA-10 from t+1 on."""
    e = t + 1
    if e >= len(cl):
        return None
    for b in range(e, len(cl) - 1):
        if cl[b] < dm[b]:
            seg = cl[e : b + 1]
            return {
                "signal_date": dates[t],
                "entry_date": dates[e],
                "exit_date": dates[b + 1],
                "sessions": b + 1 - e,
                "peak_close_pct": 100 * (seg.max() / op[e] - 1),
                "ret_pct": 100 * (op[b + 1] / op[e] - 1),
            }
    return None  # never closed below DEMA before the data ended


def _report(setups, daily, days):
    n = len(setups)
    print(f"setups (stock, swing low, swing high) with a >=20% advance, pulling back: {n}")
    print("\nFUNNEL (setups where rules 1..i all hold on at least one day)")
    prev = n
    for i, k in enumerate(RULES, 1):
        c = sum(i in s["pass_any"] for s in setups.values())
        print(f"  {i}. {k:16s} {c:6d}   keeps {c / prev:5.1%} of the previous row")
        prev = c
    listed = [s for s in setups.values() if s["list_t"] is not None]
    print("\nONE RULE REMOVED (setups that would list if only this rule were dropped)")
    for k in RULES:
        extra = sum(k in s["drop_one"] and s["list_t"] is None for s in setups.values())
        print(f"  without {k:16s} +{extra:5d}  ->  {len(listed) + extra}")
    w = daily.groupby("date")["tk"].nunique().reindex(days, fill_value=0) if len(daily) else None
    print(f"\nWATCHLIST: {len(listed)} setups listed in {W0.date()}..{W1.date()}")
    if w is not None:
        print(
            f"  stocks on the list per day: mean {w.mean():.2f}, median {w.median():.0f}, "
            f"empty on {(w == 0).mean():.0%} of days"
        )
    for col, title in (
        ("trade", "BUY NEXT OPEN AFTER LISTING"),
        ("trade_up", "BUY NEXT OPEN AFTER THE FIRST CLOSE ABOVE DEMA-10 (within 10 sessions)"),
    ):
        out = [{"ticker": s["tk"], **s[col]} for s in listed if s[col] is not None]
        pd.DataFrame(out).to_csv(run.OUT / f"watchlist_{col}{TAG}.csv", index=False)
        print(f"\n=== {title}")
        _perf(listed, col)
    if SAME:
        _perf_ss(listed, "ss", "STRONG START (1h, loose): open >= prior close, green first hour")
        _perf_ss(
            listed,
            "ss_strict",
            "STRONG START (1h, strict): open 0-3% over prior close and near the first-hour low, "
            "first hour closes in its top 30% and >= +0.5%, break by the 12:15 bar",
        )
        for mode in STOP_MODES:
            for key, what in (("ss1h", "1h entry"), ("ss15", "15m entry, first-hour range")):
                _perf_ss(listed, f"{key}_{mode}", f"STRONG START ({what}, loose), stop={mode}")


def _perf_ss(listed, key, title):
    print(f"\n=== {title}")
    print("    buy the break of the first-hour high; stop = entry bar low; no trail.")
    for hz in HORIZONS:
        name = "stop only (open trades marked at the last close)" if hz is None else f"N={hz}"
        out = [{"ticker": s["tk"], **s[key][hz]} for s in listed if s[key][hz] is not None]
        tag = "stop_only" if hz is None else f"n{hz}"
        pd.DataFrame(out).to_csv(run.OUT / f"watchlist_{key}_{tag}{TAG}.csv", index=False)
        print(f"\n-- {name}")
        for label, f in (
            ("cream watchlist", lambda s: True),
            ("+ RS top 30%", lambda s: s["rs_top30"]),
            ("+ RS + sector top 5", lambda s: s["rs_top30"] and s["sector_top5"]),
        ):
            tr = pd.DataFrame([s[key][hz] for s in listed if f(s) and s[key][hz] is not None])
            if not len(tr):
                print(f"  {label}: 0 trades")
                continue
            net = tr["ret_pct"] - 100 * RT_COST
            pf = net[net > 0].sum() / -net[net <= 0].sum()
            why = tr["reason"].value_counts(normalize=True).round(2).to_dict()
            print(
                f"  {label:22s} n={len(tr):4d} of {sum(map(f, listed))} listed  "
                f"mean {net.mean():6.2f}%  median {net.median():6.2f}%  "
                f"win {(net > 0).mean():.1%}  PF {pf:5.2f}  avg R {tr['r_mult'].mean():5.2f}  "
                f"median risk {tr['risk_pct'].median():.2f}%  "
                f"hold {tr['sessions'].median():.0f}  {why}"
            )


def _perf(listed, col):
    for label, f in (
        ("cream watchlist", lambda s: True),
        ("+ RS top 30%", lambda s: s["rs_top30"]),
        ("+ RS + sector top 5", lambda s: s["rs_top30"] and s["sector_top5"]),
        ("+ RS + sector + regime", lambda s: s["rs_top30"] and s["sector_top5"] and s["regime"]),
    ):
        tr = pd.DataFrame([s[col] for s in listed if f(s) and s[col] is not None])
        if not len(tr):
            print(f"\n{label}: 0 trades")
            continue
        net = tr["ret_pct"] - 100 * RT_COST
        pf = net[net > 0].sum() / -net[net <= 0].sum()
        by_year = tr["entry_date"].dt.year.value_counts().sort_index().to_dict()
        q = tr["peak_close_pct"].quantile([0.5, 0.75, 0.9]).round(2).tolist()
        print(f"\n{label}: {len(tr)} trades, by year {by_year}")
        print(
            f"  best close before the DEMA break, % over entry: median/75th/90th {q}, "
            f"max {tr['peak_close_pct'].max():.1f}"
        )
        print(
            f"  realised (exit next open after close < DEMA-10), net of {RT_COST:.2%}: "
            f"mean {net.mean():.2f}%  median {net.median():.2f}%  win {(net > 0).mean():.1%}  "
            f"PF {pf:.2f}  median hold {tr['sessions'].median():.0f} sessions"
        )
        print(
            f"  share reaching +5% / +10% / +20% before the break: "
            f"{(tr['peak_close_pct'] >= 5).mean():.0%} / {(tr['peak_close_pct'] >= 10).mean():.0%}"
            f" / {(tr['peak_close_pct'] >= 20).mean():.0%}"
        )


if __name__ == "__main__":
    main()
