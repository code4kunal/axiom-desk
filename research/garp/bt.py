"""GARP screen + relaxed dip entry, hold while the stock keeps passing. Rules: README.md.
Reuses the price panel, RSI, portfolio and stats of research/strong-stock-backtest.
Run: .venv/bin/python bt.py [dev|all]
"""

import importlib
import json
import os
import sys
from pathlib import Path

import garp
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
# shortcut: engine lives on branch research/strong-stock-backtest; vendor it if this merges
SSB = Path(
    os.environ.get(
        "SSB",
        "/Users/kunalsaxena/Desktop/axiom-desk/.claude/worktrees/magical-wiles-d22406"
        "/research/strong-stock-backtest",
    )
)
sys.path.insert(0, str(SSB))
dip = importlib.import_module("dip")
run = importlib.import_module("run")

DEV = ("2020-06-30", "2023-12-31")
HOLD = ("2024-01-01", "2026-11-13")
MAX_POS, WEIGHT = 20, 0.05


def month_ends(idx, start):
    i = idx[idx >= start]
    return pd.Series(i, index=i).groupby([i.year, i.month]).max().tolist()


def rsi_listed(cl):
    """RSI(14) from the first traded bar; leading NaNs (listed after the panel starts) would
    otherwise poison Wilder smoothing for the whole series."""
    r = np.full(len(cl), np.nan)
    first = np.flatnonzero(~np.isnan(cl))
    if len(first):
        f = first[0]
        r[f:] = dip.rsi(pd.Series(cl[f:]).ffill().to_numpy())
    return r


def trades(P, panel):
    """One candidate trade per trigger. Exit next open after a failed month-end screen
    (any month-end after the signal) or two closes in a row below SMA200 after entry."""
    c, o = P["c"], P["o"]
    dates = c.index
    asof = panel.reindex(dates, method="ffill").fillna(False).astype(bool)
    rows = []
    for tk in panel.columns:
        cl, op = c[tk].to_numpy(float), o[tk].to_numpy(float)
        sma = pd.Series(cl).rolling(200, min_periods=200).mean().to_numpy()
        r = rsi_listed(cl)
        below = cl < sma
        fail_me = set(np.flatnonzero(dates.isin(panel.index[~panel[tk].to_numpy()])))
        ok = P["ok"][tk].to_numpy(bool) & asof[tk].to_numpy()
        for t in range(1, len(dates) - 1):
            if not (ok[t] and cl[t] > sma[t] and r[t - 1] >= 50 > r[t]) or np.isnan(op[t + 1]):
                continue
            e = t + 1
            x, why = len(dates) - 1, "open_at_end"
            for k in range(e, len(dates) - 1):
                if k in fail_me:
                    x, why = k + 1, "screen_fail"
                    break
                if k - 1 >= e and below[k] and below[k - 1]:
                    x, why = k + 1, "sma200"
                    break
            px = cl[x] if why == "open_at_end" else op[x]
            if np.isnan(px):
                px = pd.Series(cl[: x + 1]).ffill().iloc[-1]  # stale/delisted: last close
            rows.append(
                {
                    "ticker": tk,
                    "signal_date": dates[t],
                    "entry_date": dates[e],
                    "entry": op[e],
                    "exit_date": dates[x],
                    "exit": px,
                    "reason": why,
                    "rs": P["rs_rank"][tk].iat[t],
                }
            )
    return pd.DataFrame(rows)


def main(mode="dev"):
    os.chdir(SSB)  # run.prepare reads data/ relative to its folder
    P = run.prepare("nse_all")
    data = garp.load_all()
    me = month_ends(P["c"].index, pd.Timestamp(DEV[0]))
    panel, long = garp.screen_panel(data, P["c"], me)
    panel = panel.reindex(columns=[t for t in panel.columns if t in P["c"].columns])
    sig = trades(P, panel)
    bucket = dip.size_bucket(P)
    sig["bucket"] = [bucket.at[d, t] for d, t in zip(sig.signal_date, sig.ticker, strict=True)]
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    long.to_csv(out / "screen_long.csv", index=False)
    sig.to_csv(out / "signals.csv", index=False)
    res = {
        "n_stocks_parsed": len(data),
        "passers_per_month": panel.sum(axis=1).describe().round(1).to_dict(),
    }
    wins = [("dev", DEV)] + ([("holdout", HOLD)] if mode == "all" else [])
    for name, (a, b) in wins:
        eq, tr = dip.portfolio(
            P, sig, pd.Timestamp(a), pd.Timestamp(b), max_pos=MAX_POS, weight=WEIGHT
        )
        st = dip.stats(eq, tr, P["bench"])
        st["bucket_mix"] = tr.bucket.value_counts().to_dict() if len(tr) else {}
        st["avg_hold_days"] = (
            round(float((tr.exit_date - tr.entry_date).dt.days.mean()), 1) if len(tr) else None
        )
        res[name] = st
        tr.to_csv(out / f"trades_{name}.csv", index=False)
        eq.rename("equity").to_csv(out / f"equity_{name}.csv")
    (out / "metrics.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main(*sys.argv[1:])
