"""Nifty 50, 2021-2024: setup funnel and one-gate-removed counts. Run: python funnel_audit.py"""

from dataclasses import replace

import pandas as pd
import run
from hvrp import Params, scan_stock

P = run.prepare("nifty50")
W0 = pd.Timestamp("2021-01-01")


def scan(p):
    n_sig, stages, rallies = 0, {}, set()
    for t in P["tick"]:
        m = P["c"][t].notna() & P["o"][t].notna() & P["h"][t].notna() & P["l"][t].notna()
        dates = P["c"].index[m]
        arr = [P[f][t][m].to_numpy(float) for f in ("o", "h", "l", "c", "v")]
        ok = P["ok"][t][m].to_numpy(bool)
        f = {}
        out = scan_stock(*arr, P["idx"].loc[dates].to_numpy(), ok, p, f)
        n_sig += sum(dates[c["e"]] >= W0 for c in out)
        for k, v in f.items():
            inw = {(t, s, j) for s, j in v if dates[j] >= W0}
            stages[k] = stages.get(k, 0) + len(inw)
            if k == "1_advance_20pct":
                rallies |= {(t, s) for _, s, _ in inw}
    return n_sig, dict(sorted(stages.items())), len(rallies)


base = Params(rr_min=0.0)
n, st, r = scan(base)
print("BASE (no R:R)", n, "signals; distinct swing lows with a >=20% advance:", r)
for k, v in st.items():
    print("  ", k, v)
print("ONE GATE REMOVED -> signals 2021-24")
for name, kw in {
    "poc upper 40% -> any": dict(poc_pos=0.0),
    "retracement 38-62% -> 0-100%": dict(retr=(0.0, 1.0)),
    "VAL defended -> off": dict(max_below=10**6, reclaim_within=10**6),
    "volume contraction 0.8 -> off": dict(contraction=1e9),
    "gap guard 3% -> off": dict(gap_guard=1e9),
    "pullback 5-20 bars -> 3-40": dict(pb_bars=(3, 40)),
    "advance 21-63 bars -> 10-126": dict(adv_bars=(10, 126)),
    "advance >=20% -> >=10%": dict(adv_min=0.10),
    "cooldown 20 -> 0": dict(cooldown=0),
    "reclaim level POC -> VAH": dict(level="vah"),
}.items():
    print(f"  {name:32s} {scan(replace(base, **kw))[0]}")
loose = replace(
    base, poc_pos=0.0, retr=(0.0, 1.0), max_below=10**6, reclaim_within=10**6, contraction=1e9
)
print("ALL 5 profile/pullback filters off:", scan(loose)[0])
