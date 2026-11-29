"""Accumulation at the bottom: base-breakout event study split by volume-profile numbers.

Run: python acc.py            dev 2016-23 + 2024-26 (information)
     ERA=early python acc.py  2010-15 holdout (only after a dev pass)
"""

import importlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "swing-screeners"))
swing = importlib.import_module("swing")  # engine (run, hvrp) on sys.path, and kal_up
run = swing.run
hvrp = importlib.import_module("hvrp")

BASE, PRIOR, FALL, RANGE, FRESH, HORIZON = 60, 250, 0.20, 0.25, 10, 120
COST = 0.0045
POC_MAX, UD_MIN = 0.40, 1.2
WINDOWS = {
    "dev": ("2016-01-01", "2023-12-31"),
    "2024_26": ("2024-01-01", "2026-12-31"),
    "holdout_early": ("2010-01-01", "2015-12-31"),
}


def numbers(h, lo, c, v, prev_c):
    """Accumulation numbers on base bars (arrays) and the close before the base starts."""
    prof = hvrp.volume_profile(h, lo, c, v)
    top, bot = h.max(), lo.min()
    pos = (prof["poc"] - bot) / (top - bot) if top > bot else 0.5
    chg = np.diff(np.r_[prev_c, c])
    up, dn = v[chg > 0].sum(), v[chg < 0].sum()
    return dict(poc_pos=float(pos), updown=float(up / dn) if dn > 0 else np.inf)


def events(o, h, lo, c, v, ok):
    """Event dicts (bar t, base numbers, outcomes) for one stock; README rules."""
    n = len(c)
    hs, ls, cs = pd.Series(h), pd.Series(lo), pd.Series(c)
    hh = hs.rolling(BASE).max().shift(1).to_numpy()  # max high t-60..t-1
    ll = ls.rolling(BASE).min().shift(1).to_numpy()
    peak = cs.rolling(PRIOR).max().shift(BASE + 1).to_numpy()  # max close t-310..t-61
    vbase = pd.Series(v).rolling(BASE).mean().shift(1).to_numpy()
    out, nxt = [], 0
    for t in range(BASE + PRIOR + 2, n - HORIZON):
        if t < nxt or not ok[t]:
            continue
        if not (c[t] > hh[t] and c[t - 1] <= hh[t - 1]):
            continue
        H, B = hh[t], ll[t]
        if not (c[t - BASE] <= (1 - FALL) * peak[t] and H / B - 1 <= RANGE):
            continue
        if lo[t - FRESH : t].min() <= B:
            continue
        s = slice(t - BASE, t)
        x = numbers(h[s], lo[s], c[s], v[s], c[t - BASE - 1])
        e = t + 1
        fwd = {k: c[t + k] / o[e] - 1 - COST for k in (20, 60, HORIZON)}
        held = c[e : t + HORIZON + 1].min() >= B
        out.append(
            dict(
                t=t,
                **x,
                vol_ratio=float(vbase[t] / vbase[t - BASE]) if vbase[t - BASE] > 0 else np.nan,
                acc=bool(x["poc_pos"] <= POC_MAX and x["updown"] >= UD_MIN),
                **{f"ret{k}": float(r) for k, r in fwd.items()},
                real=bool(held and fwd[HORIZON] >= 0.20),
                false=bool(not held),
            )
        )
        nxt = t + BASE
    return out


def boot_diff(a, b, n=10_000, seed=0):
    rng = np.random.default_rng(seed)
    d = [rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean() for _ in range(n)]
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]


def summary(df):
    g = df.groupby("acc").agg(
        n=("ret120", "size"),
        ret20=("ret20", "mean"),
        ret60=("ret60", "mean"),
        ret120=("ret120", "mean"),
        med120=("ret120", "median"),
        real_pct=("real", "mean"),
        false_pct=("false", "mean"),
    )
    for k in ("ret20", "ret60", "ret120", "med120", "real_pct", "false_pct"):
        g[k] = (g[k] * 100).round(2)
    return g


def verdict(df):
    a, b = df[df.acc].ret120.to_numpy(), df[~df.acc].ret120.to_numpy()
    diff = float((a.mean() - b.mean()) * 100)
    ci = [x * 100 for x in boot_diff(a, b)]
    real_up = df[df.acc].real.mean() > df[~df.acc].real.mean()
    return dict(
        diff_pts=round(diff, 2),
        ci95=[round(x, 2) for x in ci],
        real_higher=bool(real_up),
        passed=bool(diff >= 3 and ci[0] > 0 and real_up),
    )


def main():
    os.chdir(swing.SSB)
    P = run.prepare("nse_all")
    b = P["bench"].dropna()
    kn = pd.Series(swing.kal_up(b.to_numpy()), b.index)
    rows = []
    for tk in P["tick"]:
        m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
        if m.sum() < BASE + PRIOR + HORIZON + 3:
            continue
        f = {k: P[k][tk][m].to_numpy(float) for k in ("o", "h", "l", "c", "v")}
        d = P["c"].index[m]
        for ev in events(
            f["o"], f["h"], f["l"], f["c"], np.nan_to_num(f["v"]), P["ok"][tk][m].to_numpy(bool)
        ):
            ev.update(ticker=tk, date=d[ev.pop("t")])
            rows.append(ev)
    ev = pd.DataFrame(rows)
    ev["nifty_up"] = ev.date.map(kn).fillna(False).astype(bool)
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    tag = run.ERA or "main"
    ev.to_csv(out / f"events_{tag}.csv", index=False)
    wins = ["holdout_early"] if run.ERA == "early" else ["dev", "2024_26"]
    res = {}
    for w in wins:
        a, z = WINDOWS[w]
        df = ev[(ev.date >= a) & (ev.date <= z)]
        res[w] = dict(summary=summary(df).to_dict(), verdict=verdict(df))
        print(f"== {w}: {len(df)} events\n{summary(df)}\n{res[w]['verdict']}")
        for col in ("poc_pos", "updown", "vol_ratio"):
            q = pd.qcut(
                df[col].replace(np.inf, np.nan).fillna(df[col].replace(np.inf, np.nan).max()),
                3,
                labels=["low", "mid", "high"],
                duplicates="drop",
            )
            t3 = df.groupby(q, observed=True).agg(
                n=("ret120", "size"), ret120=("ret120", "mean"), real=("real", "mean")
            )
            print(f"-- by {col} tercile\n{(t3 * [1, 100, 100]).round(2)}")
        t4 = df.groupby(["nifty_up", "acc"]).agg(
            n=("ret120", "size"), ret120=("ret120", "mean"), real=("real", "mean")
        )
        print(f"-- by Nifty Kalman at t\n{(t4 * [1, 100, 100]).round(2)}", flush=True)
    (out / f"metrics_{tag}.json").write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
