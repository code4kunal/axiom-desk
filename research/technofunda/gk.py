"""GARP + each stock's Kalman Trend Levels crossover (variants 4-6, README.md).

Run: python gk.py   (prints and writes results/metrics_gk.json)
"""

import importlib
import json
import os

import numpy as np
import pandas as pd
import tf

swing, garp, bt, run = tf.swing, tf.garp, tf.bt, tf.run
BOOKS = ("GK", "GKF", "GKN", "GKB", "GKBN")
NIFTY = ("GKN", "GKBN")
BANDED = ("GKB", "GKBN")
SLOTS, WEIGHT, WARMUP = 20, 0.05, 150


def kal_lines(c):
    """Short (50) and long (150) Kalman lines per column, from each stock's first close; NaN before
    WARMUP sessions of history and on days with no close."""
    s, lo = pd.DataFrame(np.nan, c.index, c.columns), pd.DataFrame(np.nan, c.index, c.columns)
    for tk in c.columns:
        x = c[tk].dropna()
        if len(x) <= WARMUP:
            continue
        v = x.to_numpy(float)
        a, b = swing.kalman(v, 50), swing.kalman(v, 150)
        a[:WARMUP], b[:WARMUP] = np.nan, np.nan
        s.loc[x.index, tk], lo.loc[x.index, tk] = a, b
    return s, lo


def half_atr(h, lo, c, n=200):
    """0.5 x ATR(n), Wilder smoothing, from each stock's first bar (the indicator's box)."""
    out = pd.DataFrame(np.nan, c.index, c.columns)
    for tk in c.columns:
        m = c[tk].notna()
        hh, ll, cc = h[tk][m], lo[tk][m], c[tk][m]
        pc = cc.shift()
        tr = pd.concat([hh - ll, (hh - pc).abs(), (ll - pc).abs()], axis=1).max(axis=1)
        out.loc[m, tk] = 0.5 * tr.ewm(alpha=1 / n, adjust=False).mean()
    return out


def trades(book, P, panel, S, L, kn, B=None, kn_down=None):
    """One position at a time per ticker; rows as research/garp bt.trades (README variants 4-8).

    kn: Nifty up (entries allowed); kn_down: Nifty exit signal (default: not kn). B: band frame
    (0.5 x ATR200) used by the banded books; up needs short - long > B, the exit long - short > B.
    """
    c, o = P["c"], P["o"]
    dates = c.index
    asof = panel.reindex(dates, method="ffill").fillna(False).astype(bool)
    knv = kn.reindex(dates, fill_value=False).to_numpy(bool)
    kdn = ~knv if kn_down is None else kn_down.reindex(dates, fill_value=False).to_numpy(bool)
    banded = book in BANDED
    rows = []
    for tk in panel.columns:
        cl, op = c[tk].to_numpy(float), o[tk].to_numpy(float)
        s, lo = S[tk].to_numpy(float), L[tk].to_numpy(float)
        band = B[tk].to_numpy(float) if banded else np.zeros(len(dates))
        up, down = s - lo > band, lo - s > band
        cond = asof[tk].to_numpy() & P["ok"][tk].to_numpy(bool) & up
        if book in NIFTY:
            cond &= knv
        fail_me = set(np.flatnonzero(dates.isin(panel.index[~panel[tk].to_numpy()])))
        t, n = 1, len(dates)
        while t < n - 1:
            if not (cond[t] and not cond[t - 1]) or np.isnan(op[t + 1]):
                t += 1
                continue
            e = t + 1
            x, why = n - 1, "open_at_end"
            for k in range(e, n - 1):
                if k in fail_me:
                    x, why = k + 1, "screen_fail"
                    break
                if book == "GKF" and cl[k] < s[k]:
                    x, why = k + 1, "below_short"
                    break
                if book != "GKF" and down[k]:
                    x, why = k + 1, "cross_down"
                    break
                if book in NIFTY and kdn[k]:
                    x, why = k + 1, "nifty_down"
                    break
            px = cl[x] if why == "open_at_end" else op[x]
            if np.isnan(px):
                px = pd.Series(cl[: x + 1]).ffill().iloc[-1]  # stale/delisted: last close
            rows.append(
                dict(
                    ticker=tk,
                    signal_date=dates[t],
                    entry_date=dates[e],
                    entry=op[e],
                    exit_date=dates[x],
                    exit=px,
                    reason=why,
                    rs=P["rs_rank"][tk].iat[t],
                )
            )
            t = x  # the next entry needs a fresh first day after this exit
    return pd.DataFrame(rows)


def main():
    os.chdir(swing.SSB)
    dip = importlib.import_module("dip")
    P = run.prepare("nse_all")
    me = bt.month_ends(P["c"].index, pd.Timestamp(bt.DEV[0]))
    panel, _ = garp.screen_panel(garp.load_all(), P["c"], me)
    panel = panel.reindex(columns=[t for t in panel.columns if t in P["c"].columns])
    S, L = kal_lines(P["c"][panel.columns])
    B = half_atr(P["h"][panel.columns], P["l"][panel.columns], P["c"][panel.columns])
    kn = tf.frames(P)["kn"]
    nb = P["bench"].dropna().to_frame("N")
    ns, nl = kal_lines(nb)
    bx = run.MARKETS["india"]["bench"]
    if bx in P["h"].columns:
        nband = half_atr(P["h"][[bx]], P["l"][[bx]], P["c"][[bx]])[bx].reindex(nb.index)
    else:  # shortcut: no NIFTYBEES high/low in the panel, close-to-close ATR; logged below
        nband = 0.5 * nb["N"].diff().abs().ewm(alpha=1 / 200, adjust=False).mean()
    print("NIFTYBEES band from", "high/low" if bx in P["h"].columns else "closes only", flush=True)
    kn_b_up = (ns["N"] - nl["N"] > nband).reindex(P["c"].index, fill_value=False)
    kn_b_dn = (nl["N"] - ns["N"] > nband).reindex(P["c"].index, fill_value=False)
    out, res = tf.HERE / "results", {}
    for book in BOOKS:
        if book == "GKBN":
            sig = trades(book, P, panel, S, L, kn_b_up, B, kn_b_dn)
        else:
            sig = trades(book, P, panel, S, L, kn, B)
        for w, (a, b) in tf.WINDOWS.items():
            eq, tr = dip.portfolio(
                P, sig, pd.Timestamp(a), pd.Timestamp(b), max_pos=SLOTS, weight=WEIGHT
            )
            st = run.perf(eq)
            bench = P["bench"].reindex(eq.index)
            nb = run.perf(run.CAPITAL * bench / bench.iloc[0])
            s = {k: st[k] for k in ("cagr_pct", "max_dd_pct", "calmar")}
            s.update(
                trades=len(tr),
                win_pct=round(float((tr.pnl > 0).mean() * 100), 1) if len(tr) else None,
                exposure_pct=eq.attrs["exposure_pct"],
                exits=tr.reason.value_counts().to_dict() if len(tr) else {},
                nifty=dict(cagr=nb["cagr_pct"], calmar=nb["calmar"]),
            )
            res[f"{book}|{w}"] = s
            print(book, w, s, flush=True)
    (out / "metrics_gk.json").write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
