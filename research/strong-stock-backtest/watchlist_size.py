"""Nifty 50, 2021-2024: stocks per day passing each watchlist stage."""

import numpy as np
import pandas as pd
import run
from hvrp import Params, pivot_lows, volume_profile

P = run.prepare("nifty50")
p = Params()
W0 = pd.Timestamp("2021-01-01")
rows = []
for tk in P["tick"]:
    m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
    dates = P["c"].index[m]
    op, hi, lo, cl, vol = (P[f][tk][m].to_numpy(float) for f in ("o", "h", "l", "c", "v"))
    ok = P["ok"][tk][m].to_numpy(bool)
    tv = cl * vol
    piv_idx = np.flatnonzero(pivot_lows(lo, p.k))
    cache = {}
    for t in range(max(p.min_bars, 21), len(cl)):
        if dates[t] < W0 or not ok[t]:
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
        g = {"adv": True}
        if (s, j) not in cache:
            cache[(s, j)] = volume_profile(
                hi[s : j + 1],
                lo[s : j + 1],
                cl[s : j + 1],
                vol[s : j + 1],
                p.bins,
                p.va,
                p.hvn_mult,
            )
        pr = cache[(s, j)]
        g["poc"] = (pr["poc"] - sl) / rng >= p.poc_pos
        r = (sh - lo[j + 1 : t + 1].min()) / rng
        g["retr"] = p.retr[0] <= r <= p.retr[1]
        below = np.flatnonzero(cl[j + 1 : t + 1] < pr["val"])
        g["val"] = len(below) <= p.max_below
        g["contr"] = tv[j + 1 : t + 1].mean() / tv[s : j + 1].mean() <= p.contraction
        rows.append(
            {
                "date": dates[t],
                "tk": tk,
                **g,
                "rs": P["rs_rank"].at[dates[t], tk] >= 0.7,
                "sec5": P["sec_rank"].at[dates[t], tk] <= 5,
            }
        )
d = pd.DataFrame(rows)
days = pd.Index(P["c"].index[(P["c"].index >= W0)])


def per_day(mask, name):
    n = d[mask].groupby("date")["tk"].nunique().reindex(days, fill_value=0)
    zero, ever = (n == 0).mean(), d[mask]["tk"].nunique()
    print(f"{name:52s} mean/day {n.mean():5.2f}  median {n.median():3.0f}  ", end="")
    print(f"days with 0: {zero:4.0%}  distinct stocks ever {ever}")


print("trading days", len(days))
per_day(d["adv"], "1 pulling back 5-20d after a >=20% advance")
per_day(d["adv"] & d["poc"], "2 + POC upper 40%")
per_day(d["adv"] & d["poc"] & d["retr"], "3 + retracement 38-62% (so far)")
c = d["adv"] & d["poc"] & d["retr"] & d["val"]
per_day(c, "4 + VAL defended")
c &= d["contr"]
per_day(c, "5 + volume contraction  = CREAM WATCHLIST")
per_day(c & d["rs"], "6 + RS top 30%")
per_day(c & d["rs"] & d["sec5"], "7 + sector top 5")
