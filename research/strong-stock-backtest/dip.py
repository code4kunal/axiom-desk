"""Strong-stock dip study (NSE, daily). Rules were fixed before any result was seen.

Strong stock: liquid, RS rank top 30%, close above its 200-day SMA.
Pick A, strong flag: a >= 20% pole (lowest low in the 30 bars before the swing high), swing
  high 3-15 bars ago, pullback since then <= 38.2% of the pole.
Pick B, VAL in the upper half: the advance-only volume profile (swing low -> swing high,
  21-63 bars, >= 20%) has its value-area low at or above the midpoint of the range; swing
  high 3-20 bars ago.
Trigger: T1 RSI(14) crosses below 50 on day t, or T2 RSI(2) < 10.
Entry next open. Exit at the next open after the first close above the 5-day SMA, or after 10
sessions, or at a wide stop of entry - 2.5 x ATR14 (gaps fill at the open).
Portfolio: max 10 positions at 10% of equity each, best RS first, cash only, NSE costs.
Development 2016-2023; holdout 2024-01-01 to the end of the data, reported separately.

Run: python dip.py
"""

import json

import numpy as np
import pandas as pd
import run
from hvrp import Params, atr14, pivot_lows, volume_profile

DEV, HOLD = ("2016-01-01", "2023-12-31"), ("2024-01-01", "2026-12-31")
MAX_POS, WEIGHT = 10, 0.10


def rsi(x, n=14):
    """Wilder RSI; first value at index n (seeded with the simple mean of the first n moves)."""
    d = np.diff(x)
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    out = np.full(len(x), np.nan)
    if len(d) < n:
        return out
    au, ad = up[:n].mean(), dn[:n].mean()
    for i in range(n, len(x)):
        if i > n:
            au = (au * (n - 1) + up[i - 1]) / n
            ad = (ad * (n - 1) + dn[i - 1]) / n
        out[i] = 100 - 100 / (1 + au / ad) if ad else 100.0
    return out


def flag_ok(hi, lo, t, pole_min=0.20, max_retr=0.382, ago=(3, 15), pole_bars=30):
    w0 = max(t - ago[1], 0)
    j = w0 + int(np.argmax(hi[w0 : t + 1]))
    if not (ago[0] <= t - j <= ago[1]) or j < 1:
        return False
    base = lo[max(j - pole_bars, 0) : j].min()
    pole = hi[j] - base
    if pole / base < pole_min:
        return False
    return (hi[j] - lo[j + 1 : t + 1].min()) / pole <= max_retr


def val_upper_ok(hi, lo, cl, vol, piv_idx, t, cache, p):
    w0 = t - 20
    j = w0 + int(np.argmax(hi[w0 : t + 1]))
    if t - j < 3:
        return False
    cand = piv_idx[(piv_idx >= j - p.adv_bars[1]) & (piv_idx <= j - p.adv_bars[0])]
    if not len(cand):
        return False
    s = int(cand[np.argmin(lo[cand])])
    if lo[s] > lo[s : j + 1].min() or hi[j] < hi[s : t + 1].max():
        return False
    rng = hi[j] - lo[s]
    if rng / lo[s] < p.adv_min:
        return False
    if (s, j) not in cache:
        sl = slice(s, j + 1)
        cache[(s, j)] = volume_profile(hi[sl], lo[sl], cl[sl], vol[sl], p.bins, p.va)
    return (cache[(s, j)]["val"] - lo[s]) / rng >= 0.5


def dip_exit(op, hi, lo, cl, sma5, atr, e, max_hold=10, stop_mult=2.5, rule="sma5"):
    """(exit bar, price, reason) for a long bought at op[e].

    rule: "sma5" exits after a close above the 5-day SMA, "prev_high" after a close above
    the prior bar's high.
    """
    stop = op[e] - stop_mult * atr[e - 1 if e > 0 else e]
    pending = None
    for b in range(e, len(cl)):
        if pending:
            return b, op[b], pending
        if b > e and op[b] <= stop:
            return b, op[b], "stop"
        if lo[b] <= stop:
            return b, stop, "stop"
        if cl[b] > (sma5[b] if rule == "sma5" else hi[b - 1] if b > 0 else np.inf):
            pending = rule
        elif b - e + 1 >= max_hold:
            pending = "time"
    return len(cl) - 1, cl[-1], "open_at_end"


def size_bucket(P):
    """Point-in-time size proxy: daily rank by 20-day median traded value among liquid names.

    shortcut: traded value stands in for market cap (no free PIT cap data); swap in NSE
    index membership if a history file appears.
    """
    r = P["tv20"].where(P["ok"]).rank(axis=1, ascending=False)
    lab = np.select([r <= 100, r <= 250, r <= 500], ["L", "M", "S"], "X")  # X: micro, below 500
    return pd.DataFrame(lab, r.index, r.columns)


def signals(P, rule="sma5"):
    p = Params()
    rows = []
    bucket = size_bucket(P)
    for tk in P["tick"]:
        m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
        if m.sum() < 300:
            continue
        dates = P["c"].index[m]
        op, hi, lo, cl, vol = (P[f][tk][m].to_numpy(float) for f in ("o", "h", "l", "c", "v"))
        ok = P["ok"][tk][m].to_numpy(bool)
        rs = P["rs_rank"][tk][m].to_numpy(float)
        sma200 = pd.Series(cl).rolling(200).mean().to_numpy()
        sma5 = pd.Series(cl).rolling(5).mean().to_numpy()
        r14, r2, atr = rsi(cl, 14), rsi(cl, 2), atr14(hi, lo, cl)
        piv_idx = np.flatnonzero(pivot_lows(lo, p.k))
        cache, busy_until = {}, {"T1": -1, "T2": -1}
        for t in range(252, len(cl) - 1):
            if dates[t] < pd.Timestamp(DEV[0]) or not ok[t] or not rs[t] >= 0.7:
                continue
            if not cl[t] > sma200[t]:
                continue
            trig = {"T1": r14[t] < 50 <= r14[t - 1], "T2": r2[t] < 10}
            if not any(v and t > busy_until[k] for k, v in trig.items()):
                continue
            fa = flag_ok(hi, lo, t)
            fb = val_upper_ok(hi, lo, cl, vol, piv_idx, t, cache, p)
            if not (fa or fb):
                continue
            for k, v in trig.items():
                if not v or t <= busy_until[k]:
                    continue
                x, px, why = dip_exit(op, hi, lo, cl, sma5, atr, t + 1, rule=rule)
                busy_until[k] = x  # one open trade per stock per trigger
                rows.append(
                    {
                        "ticker": tk,
                        "trigger": k,
                        "flag": fa,
                        "val_upper": fb,
                        "signal_date": dates[t],
                        "entry_date": dates[t + 1],
                        "exit_date": dates[x],
                        "entry": op[t + 1],
                        "exit": px,
                        "reason": why,
                        "rs": rs[t],
                        "bucket": bucket.at[dates[t], tk],
                        "sessions": x - (t + 1),
                        "sig20": P["sig20"][tk].iloc[np.flatnonzero(m)[t]],
                        "adv20": P["tv20"][tk].iloc[np.flatnonzero(m)[t]],
                    }
                )
    return pd.DataFrame(rows)


def portfolio(P, sig, start, end, max_pos=MAX_POS, weight=WEIGHT, quota=None):
    """Equal 10% slots, max 10 positions, cash only, NSE costs; marked at the close."""
    cfg = run.MARKETS["india"]
    c = P["c"].ffill()
    dates = c.index[(c.index >= start) & (c.index <= end)]
    by_day = {d: g.sort_values("rs", ascending=False) for d, g in sig.groupby("entry_date")}
    cash, eq_prev, held, trades, curve, expo = run.CAPITAL, run.CAPITAL, {}, [], [], []
    for d in dates:
        for _, r in by_day.get(d, pd.DataFrame()).iterrows():
            if r.ticker in held or len(held) >= max_pos:
                continue
            if quota and sum(h[0].bucket == r.bucket for h in held.values()) >= quota[r.bucket]:
                continue
            fill = r.entry * (1 + cfg["slip"])
            qty = np.floor(min(weight * eq_prev, cash / 1.002) / fill)
            if qty < 1:
                continue
            cost = qty * fill + cfg["fees"]("buy", qty * fill)
            cash -= cost
            held[r.ticker] = (r, qty, cost)
        for tk in [k for k, (r, _, _) in held.items() if r.exit_date == d]:
            r, qty, cost = held.pop(tk)
            if r.reason == "open_at_end" and d == dates[-1]:
                held[tk] = (r, qty, cost)  # still open on the last session: marked, not closed
                continue
            f = r.exit * (1 - cfg["slip"])
            net = qty * f - cfg["fees"]("sell", qty * f)
            cash += net
            trades.append(
                {**r.to_dict(), "qty": qty, "pnl": net - cost, "ret_pct": 100 * (net / cost - 1)}
            )
        eq_prev = cash + sum(q * c.at[d, k] for k, (_, q, _) in held.items())
        curve.append(eq_prev)
        expo.append(1 - cash / eq_prev)
    eq = pd.Series(curve, index=dates)
    eq.attrs["exposure_pct"] = round(100 * float(np.mean(expo)), 1) if expo else 0.0
    return eq, pd.DataFrame(trades)


def stats(eq, tr, bench):
    s = run.perf(eq, run.CAPITAL * bench.reindex(eq.index) / bench.reindex(eq.index).iloc[0])
    b = run.perf(run.CAPITAL * bench.reindex(eq.index) / bench.reindex(eq.index).iloc[0])
    w, lo = tr[tr.pnl > 0], tr[tr.pnl <= 0]
    return {
        "trades": len(tr),
        "win_rate_pct": round(100 * len(w) / len(tr), 1) if len(tr) else None,
        "avg_win_pct": round(w.ret_pct.mean(), 2) if len(w) else None,
        "avg_loss_pct": round(lo.ret_pct.mean(), 2) if len(lo) else None,
        "profit_factor": round(w.pnl.sum() / -lo.pnl.sum(), 2) if len(lo) else None,
        "cagr_pct": s["cagr_pct"],
        "max_dd_pct": s["max_dd_pct"],
        "calmar": s["calmar"],
        "sharpe": s["sharpe_rf0"],
        "sortino": s["sortino_rf0"],
        "beta": s.get("beta"),
        "alpha_ann_pct": s.get("alpha_ann_pct"),
        "dd_duration_sessions": s["dd_duration_sessions"],
        "exposure_pct": eq.attrs.get("exposure_pct"),
        "exits": tr.reason.value_counts().to_dict() if len(tr) else {},
        "bench_cagr_pct": b["cagr_pct"],
        "bench_max_dd_pct": b["max_dd_pct"],
        "bench_calmar": b["calmar"],
        "bench_sharpe": b["sharpe_rf0"],
    }


def main():
    P = run.prepare("india")
    sig = signals(P)
    out = run.OUT / "dip"
    out.mkdir(parents=True, exist_ok=True)
    sig.to_csv(out / "signals.csv", index=False)
    res = {}
    for trig in ("T1", "T2"):
        for pick, f in (("A_or_B", lambda s: s), ("A_flag", lambda s: s[s.flag]),
                        ("B_val_upper", lambda s: s[s.val_upper])):  # fmt: skip
            g = f(sig[sig.trigger == trig])
            for per, (a, b) in (("dev_2016_2023", DEV), ("holdout_2024_2026", HOLD)):
                eq, tr = portfolio(P, g, pd.Timestamp(a), pd.Timestamp(b))
                key = f"{trig}|{pick}|{per}"
                res[key] = stats(eq, tr, P["bench"])
                if pick == "A_or_B":
                    tr.to_csv(out / f"trades_{trig}_{per}.csv", index=False)
                    eq.rename("equity").to_csv(out / f"equity_{trig}_{per}.csv")
    (out / "metrics.json").write_text(json.dumps(res, indent=1, default=str))
    for k, v in res.items():
        print(k, {x: v[x] for x in ("trades", "win_rate_pct", "avg_win_pct", "avg_loss_pct",
              "profit_factor", "cagr_pct", "max_dd_pct", "calmar", "sharpe", "bench_cagr_pct",
              "bench_max_dd_pct", "bench_calmar", "bench_sharpe")})  # fmt: skip


if __name__ == "__main__":
    main()
