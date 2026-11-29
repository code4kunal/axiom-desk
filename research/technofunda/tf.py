"""Techno-funda: GARP picks, SMA200/RS/26-week-high timing, Nifty Kalman gate. Rules: README.md.

Run: python tf.py   (prints and writes results/metrics.json)
"""

import importlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
# shortcut: GARP code + Screener cache live on claude/garp-screener-backtest-3fc2d0; vendor on merge
GARP = Path(
    os.environ.get(
        "GARP",
        "/Users/kunalsaxena/Desktop/axiom-desk/.claude/worktrees/garp-screener-backtest-3fc2d0/research/garp",
    )
)
sys.path.insert(0, str(HERE.parent / "swing-screeners"))
swing = importlib.import_module("swing")  # kal_up, and the engine (run, dip) on sys.path
sys.path.insert(0, str(GARP))
garp = importlib.import_module("garp")
bt = importlib.import_module("bt")
run = swing.run

WINDOWS = {"dev": ("2020-07-01", "2023-12-31"), "2024_26": ("2024-01-01", "2026-11-13")}
MAX_NAMES, MIN_SLOTS, RS_MIN = 20, 10, 0.70
BOOKS = ("G", "TF", "TFKN", "TFHKN")


def frames(P):
    """Per-day frames: SMA200, 126-session high seen this month, week-end flag, Nifty KN."""
    c = P["c"]
    sma200 = c.rolling(200, min_periods=200).mean()
    high = c >= c.rolling(126, min_periods=126).max()
    month_high = high.groupby([c.index.year, c.index.month]).cummax()
    idx = c.index
    week_end = pd.Series(
        np.r_[
            idx[1:].isocalendar().week.to_numpy() != idx[:-1].isocalendar().week.to_numpy(), True
        ],
        idx,
    )
    b = P["bench"].dropna()
    kn = pd.Series(swing.kal_up(b.to_numpy()), b.index).reindex(idx, fill_value=False)
    return dict(sma200=sma200, month_high=month_high, week_end=week_end, kn=kn)


def picks(book, sd, P, panel, F):
    """{ticker: weight} for one book on signal day sd (README table)."""
    if sd not in panel.index:
        return {}
    names = [t for t in panel.columns if panel.at[sd, t] and P["ok"].at[sd, t]]
    if book == "G":
        return {t: 1 / len(names) for t in names}
    if book in ("TFKN", "TFHKN") and not F["kn"].at[sd]:
        return {}
    c, rs = P["c"].loc[sd], P["rs_rank"].loc[sd]
    if book == "TFHKN":
        names = [t for t in names if F["month_high"].at[sd, t]]
    else:
        names = [t for t in names if c[t] > F["sma200"].at[sd, t] and rs[t] >= RS_MIN]
    names = sorted(names, key=lambda t: -np.nan_to_num(rs[t]))[:MAX_NAMES]
    return {t: 1 / max(len(names), MIN_SLOTS) for t in names}


def stops(book, P, F):
    """Bool frame: sell the held name at the next open (rotation.backtest `stop`)."""
    if book == "G":
        return None
    we = F["week_end"].to_numpy()[:, None]
    s = (P["c"] < F["sma200"]).to_numpy() & we
    if book in ("TFKN", "TFHKN"):
        s |= (~F["kn"].to_numpy(bool))[:, None] & we
    return pd.DataFrame(s, index=P["c"].index, columns=P["c"].columns)


def main():
    os.chdir(swing.SSB)
    rot = importlib.import_module("rotation")
    P = run.prepare("nse_all")
    me = bt.month_ends(P["c"].index, pd.Timestamp(bt.DEV[0]))
    panel, _ = garp.screen_panel(garp.load_all(), P["c"], me)
    panel = panel.reindex(columns=[t for t in panel.columns if t in P["c"].columns])
    F = frames(P)
    out, res = HERE / "results", {}
    out.mkdir(exist_ok=True)
    for book in BOOKS:
        for w, (a, b) in WINDOWS.items():
            eq, per = rot.backtest(
                P,
                [],
                pd.Timestamp(a),
                pd.Timestamp(b),
                regime=False,
                targets=lambda sd, book=book: picks(book, sd, P, panel, F),
                stop=stops(book, P, F),
            )
            bench = P["bench"].reindex(eq.index)
            s = rot.summary(eq, per, bench)
            nifty = rot.summary(run.CAPITAL * bench / bench.iloc[0], np.array([]), bench)
            s["vs_nifty"] = dict(cagr=nifty["cagr_pct"], calmar=nifty["calmar"])
            s["names"] = float(
                np.mean(
                    [len(picks(book, sd, P, panel, F)) for sd in me if a <= str(sd.date()) <= b]
                )
            )
            res[f"{book}|{w}"] = s
            eq.rename("equity").to_csv(out / f"equity_{book}_{w}.csv")
            print(
                book,
                w,
                {k: s[k] for k in ("cagr_pct", "max_dd_pct", "calmar", "position_win_pct")},
                "nifty",
                s["vs_nifty"],
                "names",
                round(s["names"], 1),
                flush=True,
            )
    (out / "metrics.json").write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
