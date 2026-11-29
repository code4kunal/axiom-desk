"""Watchlist audit, NSE 2021-2025: POC position by profile method; pullback depth by RS."""

import numpy as np
import pandas as pd
import run
from hvrp import Params, pivot_lows, volume_profile

P = run.prepare("india")
p = Params()
W0, W1 = pd.Timestamp("2021-01-01"), pd.Timestamp("2025-12-31")
c_all = P["c"]
jump = ((c_all / c_all.shift(1)) < 0.6) | ((c_all / c_all.shift(1)) > 1.67)
rows = []
for tk in P["tick"]:
    m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
    if m.sum() < 300:
        continue
    dates = P["c"].index[m]
    op, hi, lo, cl, vol = (P[f][tk][m].to_numpy(float) for f in ("o", "h", "l", "c", "v"))
    jmp = jump[tk][m].to_numpy(bool)
    piv_idx = np.flatnonzero(pivot_lows(lo, p.k))
    seen = set()
    for t in range(p.min_bars, len(cl)):
        if not (W0 <= dates[t] <= W1):
            continue
        w0 = t - 20
        j = w0 + int(np.argmax(hi[w0 : t + 1]))
        if t - j < 5:
            continue
        cand = piv_idx[(piv_idx >= j - 63) & (piv_idx <= j - 21)]
        if not len(cand):
            continue
        s = int(cand[np.argmin(lo[cand])])
        if lo[s] > lo[s : j + 1].min() or hi[j] < hi[s : t + 1].max():
            continue
        sh, sl = hi[j], lo[s]
        rng = sh - sl
        if rng / sl < 0.2 or (s, j) in seen:
            continue
        seen.add((s, j))
        pr = volume_profile(hi[s : j + 1], lo[s : j + 1], cl[s : j + 1], vol[s : j + 1])
        # alt 1: volume at the close price
        h1, e1 = np.histogram(cl[s : j + 1], bins=50, range=(sl, sh), weights=vol[s : j + 1])
        poc_close = (e1[np.argmax(h1)] + e1[np.argmax(h1) + 1]) / 2
        # alt 2: time-at-price (TPO, no volume)
        h2, _ = np.histogram(cl[s : j + 1], bins=50, range=(sl, sh))
        poc_tpo = (e1[np.argmax(h2)] + e1[np.argmax(h2) + 1]) / 2
        # alt 3: nearest pivot low (latest in window) instead of lowest
        s3 = int(cand[-1])
        pr3 = (
            volume_profile(hi[s3 : j + 1], lo[s3 : j + 1], cl[s3 : j + 1], vol[s3 : j + 1])
            if lo[s3] < sh
            else None
        )
        # where was price in the range, bar by bar (time share in upper 40%)
        up_time = ((cl[s : j + 1] - sl) / rng >= 0.6).mean()
        rows.append(
            dict(
                tk=tk,
                n=j - s + 1,
                adv=rng / sl,
                pos=(pr["poc"] - sl) / rng,
                pos_close=(poc_close - sl) / rng,
                pos_tpo=(poc_tpo - sl) / rng,
                pos_near=((pr3["poc"] - lo[s3]) / (sh - lo[s3])) if pr3 else np.nan,
                up_time=up_time,
                retr=(sh - lo[j + 1 : min(j + 21, len(lo))].min()) / rng
                if j + 1 < len(lo)
                else np.nan,
                rs=P["rs_rank"].at[dates[j], tk],
                split=bool(jmp[s : t + 1].any()),
            )
        )
d = pd.DataFrame(rows)
print(
    "distinct setups",
    len(d),
    "stocks",
    d.tk.nunique(),
    "with an unadjusted split/jump inside:",
    int(d.split.sum()),
)
for col, name in [
    ("pos", "ours: volume spread over each bar's range"),
    ("pos_close", "volume at close price"),
    ("pos_tpo", "time at price (no volume)"),
    ("pos_near", "ours, but nearest swing low"),
]:
    x = d[col].dropna()
    print(
        f"{name:42s} share POC>=0.60: {(x >= 0.6).mean():.1%}  "
        f">=0.667: {(x >= 0.667).mean():.1%}  median pos {x.median():.2f}"
    )
print("share of bars spent in the top 40% of the range: median", round(d.up_time.median(), 2))
print(
    "POC position histogram (ours):",
    np.histogram(d.pos, bins=[0, 0.2, 0.4, 0.6, 0.8, 1.0001])[0].tolist(),
)
print("advance length bars median", d.n.median(), " advance size median", round(d.adv.median(), 3))

x = d.dropna(subset=["retr"])
print("deepest pullback within 20 sessions of the swing high, share of the advance:")
print(
    "  quantiles 25/50/75:",
    x.retr.quantile([0.25, 0.5, 0.75]).round(2).tolist(),
    " <0.382:",
    f"{(x.retr < 0.382).mean():.1%}",
    " 0.382-0.618:",
    f"{x.retr.between(0.382, 0.618).mean():.1%}",
    " >0.618:",
    f"{(x.retr > 0.618).mean():.1%}",
)
for nm, g in (("RS top 30% at the swing high", x[x.rs >= 0.7]), ("RS bottom 70%", x[x.rs < 0.7])):
    print(
        f"  {nm:30s} n={len(g)} median retr {g.retr.median():.2f}"
        f"  <0.382: {(g.retr < 0.382).mean():.1%}"
        f"  in band: {g.retr.between(0.382, 0.618).mean():.1%}"
    )
