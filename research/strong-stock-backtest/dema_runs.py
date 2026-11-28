"""Nifty 50, 2021-2024: runs above the 10-day DEMA, no other filter. Run: python dema_runs.py"""

import numpy as np
import pandas as pd
import run
from hvrp import dema

P = run.prepare("nifty50")
W0, W1 = pd.Timestamp("2021-01-01"), pd.Timestamp("2024-12-31")
runs = []
for tk in P["tick"]:
    c = P["c"][tk].dropna()
    o = P["o"][tk].reindex(c.index)
    dm = dema(c.to_numpy(), 10)
    cl = c.to_numpy()
    op = o.to_numpy()
    idx = c.index
    above = cl > dm
    i = 1
    while i < len(cl):
        if above[i] and not above[i - 1] and idx[i] >= W0:  # first close above DEMA
            k = i
            while k + 1 < len(cl) and above[k + 1]:
                k += 1  # last close above
            ended = k + 1 < len(cl)  # bar k+1 closed below DEMA
            seg = cl[i : k + 1]
            ex = op[k + 2] if k + 2 < len(cl) else cl[-1]  # sell next open after the close below
            runs.append(
                {
                    "tk": tk,
                    "start": idx[i],
                    "days": k - i + 1,
                    "peak_close_pct": 100 * (seg.max() / cl[i] - 1),
                    "realised_pct": 100 * (ex / op[i + 1] - 1) if i + 1 < len(cl) else np.nan,
                    "ended": ended,
                }
            )
            i = k + 1
        i += 1
r = pd.DataFrame(runs)
print(
    "runs", len(r), "stocks", r.tk.nunique(), "runs/stock/yr", round(len(r) / r.tk.nunique() / 4, 1)
)
q = [0.5, 0.75, 0.9, 0.99]
print(
    "days above DEMA (quantiles 50/75/90/99):",
    r.days.quantile(q).round(1).tolist(),
    "max",
    r.days.max(),
)
print(
    "peak close run-up % (from 1st close above):",
    r.peak_close_pct.quantile(q).round(2).tolist(),
    "max",
    round(r.peak_close_pct.max(), 1),
)
for th in (5, 10, 20):
    hit = r.peak_close_pct >= th
    print(
        f"runs reaching >= {th}% before the first close below DEMA: {hit.sum()} ({hit.mean():.1%})"
    )
z = r.realised_pct.dropna()
print("realised: buy next open after the cross, sell next open after the first close below:")
pf = z[z > 0].sum() / -z[z <= 0].sum()
print(
    f"  mean {z.mean():.2f}%  median {z.median():.2f}%  win rate {(z > 0).mean():.1%}  PF {pf:.2f}"
)
print("top 10 runs:")
print(
    r.sort_values("peak_close_pct", ascending=False)
    .head(10)[["tk", "start", "days", "peak_close_pct", "realised_pct"]]
    .round(1)
    .to_string(index=False)
)
