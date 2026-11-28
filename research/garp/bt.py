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


def screen_targets(P, panel):
    """Variant 2: on signal day sd, equal weight over names passing the screen and liquid."""

    def targets(sd):
        if sd not in panel.index:
            return {}
        names = [t for t in panel.columns if panel.at[sd, t] and P["ok"].at[sd, t]]
        return {t: 1 / len(names) for t in names}

    return targets


def screen_only(a="2020-07-01", b=DEV[1], tag="dev"):
    os.chdir(SSB)
    rot = importlib.import_module("rotation")
    P = run.prepare("nse_all")
    me = month_ends(P["c"].index, pd.Timestamp(DEV[0]))
    panel, _ = garp.screen_panel(garp.load_all(), P["c"], me)
    panel = panel.reindex(columns=[t for t in panel.columns if t in P["c"].columns])
    a, b = pd.Timestamp(a), pd.Timestamp(b)
    eq, per = rot.backtest(P, [], a, b, regime=False, targets=screen_targets(P, panel))
    bench = P["bench"].reindex(eq.index)
    res = {
        "book": rot.summary(eq, per, bench),
        "nifty": rot.summary(run.CAPITAL * bench / bench.iloc[0], np.array([]), bench),
        "names_held": panel.loc[: me[-1]].sum(axis=1).describe().round(1).to_dict(),
    }
    out = HERE / "results"
    (out / f"metrics_screen_only_{tag}.json").write_text(json.dumps(res, indent=1, default=str))
    eq.rename("equity").to_csv(out / f"equity_screen_only_{tag}.csv")
    print(json.dumps(res, indent=1, default=str))


def ladder_targets(garp_t, atrend, defence, label):
    """Variant 3: refine.py's ladder with the GARP book as the stock sleeve."""
    mix = importlib.import_module("refine").mix
    steps = {
        1: garp_t,
        2: lambda sd: mix([(0.5, garp_t(sd)), (0.5, atrend(sd))]),
        3: atrend,
        4: defence,
    }
    return lambda sd: steps[label[sd]](sd)


def combo():
    os.chdir(SSB)
    rot, ref = importlib.import_module("rotation"), importlib.import_module("refine")
    P = run.prepare("nse_all")
    cal = P["c"].index
    me = month_ends(cal, pd.Timestamp(DEV[0]))
    panel, _ = garp.screen_panel(garp.load_all(), P["c"], me)
    panel = panel.reindex(columns=[t for t in panel.columns if t in P["c"].columns])
    g = screen_targets(P, panel)
    assets = (
        pd.read_csv(run.DATA / "assets.csv", index_col=0, parse_dates=True).reindex(cal).ffill()
    )
    asma = assets.rolling(200).mean()
    P["c"], P["o"] = pd.concat([P["c"], assets], axis=1), pd.concat([P["o"], assets], axis=1)

    def atrend(sd):
        return ref.trend_weights(assets.loc[sd], asma.loc[sd], ref.TREND)

    def defence(sd):
        return ref.trend_weights(assets.loc[sd], asma.loc[sd], ("gold", "gilt"))

    nb = assets["niftybees"]
    vol20 = nb.pct_change().rolling(20).std()
    mid = pd.read_csv(run.DATA / "sectors.csv", index_col=0, parse_dates=True)["midcap50"]
    mid = mid.reindex(cal).ffill()
    up, wide = nb > nb.rolling(200).mean(), mid > mid.rolling(200).mean()
    stress = vol20 > vol20.rolling(252).median()
    label = pd.Series([ref.regime_label(*x) for x in zip(up, wide, stress, strict=True)], cal)
    books = {
        "garp_regime": ladder_targets(g, atrend, defence, label),
        "garp_half": lambda sd: ref.mix([(0.5, g(sd)), (0.5, atrend(sd))]),
        "garp_only": g,
        "asset_only": atrend,
    }
    a, b = pd.Timestamp("2020-07-01"), pd.Timestamp(DEV[1])
    res = {}
    for name, t in books.items():
        eq, per = rot.backtest(P, [], a, b, regime=False, targets=t)
        bench = P["bench"].reindex(eq.index)
        s = rot.summary(eq, per, bench)
        nifty = run.perf(bench)["cagr_pct"]
        s["nifty_cagr"] = nifty
        s["gate_pass"] = bool(s["calmar"] >= 1.75 and s["cagr_pct"] >= 2 * nifty)
        res[name] = s
        eq.rename("equity").to_csv(HERE / "results" / f"equity_{name}_dev.csv")
    sig = [cal[cal.get_loc(d) - 1] for d in ref.month_firsts(cal, a) if d <= b]
    res["regime_months"] = pd.Series([label[d] for d in sig]).value_counts().sort_index().to_dict()
    (HERE / "results" / "metrics_combo.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


def main(mode="dev"):
    if mode == "screen":
        return screen_only()
    if mode == "holdout":
        return screen_only("2024-01-01", HOLD[1], "holdout")
    if mode == "combo":
        return combo()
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
