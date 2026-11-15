"""Pure per-stock logic: causal pivots, advance-only volume profile, HVRP reclaim signal, exits.

All arrays are one stock's daily bars in date order. A signal at bar t uses data <= t only;
it fills at the next open (t + 1). Rules and defaults are documented in README.md.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Params:
    k: int = 3  # fractal pivot half-width; a pivot is known k bars after it
    adv_min: float = 0.20  # advance >= 20% from swing low to swing high
    adv_bars: tuple = (21, 63)  # advance spans 1-3 months
    pb_bars: tuple = (5, 20)  # sessions from swing high to signal
    retr: tuple = (0.382, 0.618)  # pullback depth as a fraction of the advance
    bins: int = 50
    va: float = 0.70
    poc_pos: float = 0.60  # POC in the upper 40% of the advance range
    level: str = "poc"  # reclaim level: advance-only "poc" or "vah"
    max_below: int = 2  # closes below advance VAL allowed during pullback
    reclaim_within: int = 5  # sessions from first close below VAL to the reclaim
    contraction: float = 0.80  # pullback traded value / advance traded value
    gap_guard: float = 1.03  # skip if next open > level * 1.03
    atr_buf: float = 0.25  # stop = pullback low - 0.25 * ATR14
    rr_min: float = 1.5  # (TP1 - entry) / (entry - stop)
    hvn_mult: float = 1.5
    cooldown: int = 20
    time_stop: int = 20
    min_bars: int = 252
    exit: str = "hvrp"  # "hvrp": TP1/TP2/runner/VAL/time exits; "dema": stop + close below DEMA
    dema_n: int = 10


def pivot_lows(lo, k=3):
    """True at i when lo[i] is a fractal low over i-k..i+k. Usable only from bar i + k."""
    n = len(lo)
    out = np.zeros(n, bool)
    for i in range(k, n - k):
        if lo[i] < lo[i - k : i].min() and lo[i] <= lo[i + 1 : i + k + 1].min():
            out[i] = True
    return out


def atr14(hi, lo, cl):
    prev = np.r_[cl[0], cl[:-1]]
    tr = np.maximum(hi, prev) - np.minimum(lo, prev)
    c = np.cumsum(np.r_[0.0, tr])
    out = np.full(len(tr), np.nan)
    out[13:] = (c[14:] - c[:-14]) / 14
    return out


def dema(x, n=10):
    """Double EMA, 2*EMA - EMA(EMA), alpha 2/(n+1), seeded with the first value. Causal."""
    a = 2 / (n + 1)
    e1, e2 = np.empty(len(x)), np.empty(len(x))
    e1[0] = e2[0] = x[0]
    for i in range(1, len(x)):
        e1[i] = a * x[i] + (1 - a) * e1[i - 1]
        e2[i] = a * e1[i] + (1 - a) * e2[i - 1]
    return 2 * e1 - e2


def simulate_exits_dema(op, lo, cl, e, stop, dm):
    """Whole position: initial stop (gaps fill at the open), else exit at the next open after
    the first close below DEMA. No fixed target."""
    pending = False
    for b in range(e, len(cl)):
        if pending:
            return [(b, 1.0, op[b], "dema")]
        if b > e and op[b] <= stop:
            return [(b, 1.0, op[b], "stop")]
        if lo[b] <= stop:
            return [(b, 1.0, stop, "stop")]
        pending = cl[b] < dm[b]
    return [(len(cl) - 1, 1.0, cl[-1], "open_at_end")]


def volume_profile(hi, lo, cl, vol, bins=50, va=0.70, hvn_mult=1.5):
    """Daily-bar proxy profile: each bar's volume spread uniformly over [low, high]."""
    edges = np.linspace(lo.min(), hi.max(), bins + 1)
    if edges[-1] <= edges[0]:
        edges = np.linspace(edges[0] - 0.5, edges[0] + 0.5, bins + 1)
    prof = np.zeros(bins)
    for h, low, c, v in zip(hi, lo, cl, vol, strict=True):
        if h > low:
            ov = np.minimum(edges[1:], h) - np.maximum(edges[:-1], low)
            prof += v * np.clip(ov, 0, None) / (h - low)
        else:
            prof[min(max(np.searchsorted(edges, c, "right") - 1, 0), bins - 1)] += v
    centers = (edges[:-1] + edges[1:]) / 2
    top = np.flatnonzero(prof == prof.max())
    # tie: closest to the window's last close, then the higher price
    poc = top[np.lexsort((-centers[top], np.abs(centers[top] - cl[-1])))[0]]
    a = b = poc
    tot = prof[poc]
    while tot < va * prof.sum() - 1e-9:
        up = prof[b + 1] if b + 1 < bins else -1.0
        dn = prof[a - 1] if a > 0 else -1.0
        if up >= dn:
            b += 1
            tot += up
        else:
            a -= 1
            tot += dn
    mean = prof.mean()
    hvn = [
        centers[i]
        for i in range(bins)
        if prof[i] >= hvn_mult * mean
        and (i == 0 or prof[i] >= prof[i - 1])
        and (i == bins - 1 or prof[i] >= prof[i + 1])
    ]
    return {
        "edges": edges,
        "centers": centers,
        "vol": prof,
        "poc": centers[poc],
        "vah": edges[b + 1],
        "val": edges[a],
        "hvn": hvn,
    }


def simulate_exits(op, hi, lo, cl, piv, e, stop, tp1, tp2, val, time_stop=20, k=3):
    """Exit schedule [(bar, fraction_of_initial, price, reason)] for a long entered at op[e].

    Stop wins a bar where stop and target both trade. Gaps fill at the open. 40% at TP1,
    40% at TP2, the rest trails confirmed swing lows after TP2. Close-based exits
    (2 closes below VAL, 20-session time stop) fill at the next open.
    """
    entry = op[e]
    rem, out = 1.0, []
    hit1 = hit2 = False
    trail, below, pending = stop, 0, None
    for b in range(e, len(cl)):
        pv = b - 1 - k
        if pv >= e and piv[pv]:
            trail = max(trail, lo[pv])
        if pending:
            out.append((b, rem, op[b], pending))
            return out
        prot = max(stop, trail) if hit2 else stop
        if b > e and op[b] <= prot:
            out.append((b, rem, op[b], "stop" if prot == stop else "trail"))
            return out
        if lo[b] <= prot:
            out.append((b, rem, prot, "stop" if prot == stop else "trail"))
            return out
        for lvl, name in ((tp1, "tp1"), (tp2, "tp2")):
            done = hit1 if name == "tp1" else hit2
            if not done and hi[b] >= lvl:
                px = op[b] if (b > e and op[b] >= lvl) else lvl
                out.append((b, 0.4, px, name))
                rem -= 0.4
                if name == "tp1":
                    hit1 = True
                else:
                    hit2 = True
        below = below + 1 if cl[b] < val else 0
        if below >= 2:
            pending = "invalidation"
        elif b == e + time_stop and not hit1 and cl[b] < entry + 0.5 * (tp1 - entry):
            pending = "time"
    out.append((len(cl) - 1, rem, cl[-1], "open_at_end"))
    return out


def scan_stock(op, hi, lo, cl, vol, bench, ok, p, funnel=None):
    """HVRP reclaim candidates for one stock. ok[t] = universe-eligible at t.

    funnel, if given, collects the distinct (swing low, swing high) setups reaching each stage.
    """
    f = {} if funnel is None else funnel

    def reach(stage, key):
        f.setdefault(stage, set()).add(key)

    n = len(cl)
    piv = pivot_lows(lo, p.k)
    piv_idx = np.flatnonzero(piv)
    atr = atr14(hi, lo, cl)
    dm = dema(cl, p.dema_n) if p.exit == "dema" else None
    tv = cl * vol
    out, used, cool, cache = [], set(), -1, {}
    for t in range(max(p.min_bars, p.pb_bars[1] + 1, 14), n - 1):
        if t < cool or not ok[t]:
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
        if rng / sl < p.adv_min or (s, j) in used:
            continue
        reach("1_advance_20pct", (s, j))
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
        prof = cache[(s, j)]
        pos = (prof["poc"] - sl) / rng
        if pos < p.poc_pos:
            continue
        reach("2_poc_upper", (s, j))
        x = prof[p.level]
        if not (cl[t] >= x > cl[t - 1]):
            continue
        reach("3_reclaim_cross", (s, j))
        lp = lo[j + 1 : t + 1].min()
        r = (sh - lp) / rng
        if not (p.retr[0] <= r <= p.retr[1]):
            continue
        reach("4_retracement_band", (s, j))
        below = np.flatnonzero(cl[j + 1 : t + 1] < prof["val"])
        if len(below) > p.max_below or (len(below) and t - (j + 1 + below[0]) > p.reclaim_within):
            continue
        reach("5_val_defended", (s, j))
        if tv[j + 1 : t].mean() / tv[s : j + 1].mean() > p.contraction:
            continue
        reach("6_volume_contraction", (s, j))
        # setup triggered: consumed whether or not it becomes a trade
        used.add((s, j))
        cool = t + p.cooldown
        e = t + 1
        entry = op[e]
        stop = lp - p.atr_buf * atr[t]
        if not (stop < entry <= x * p.gap_guard):
            continue
        reach("7_fillable_open", (s, j))
        tp1 = min([sh] + [h for h in prof["hvn"] if h > entry])
        if tp1 <= entry:
            continue
        rr = (tp1 - entry) / (entry - stop)
        if rr < p.rr_min:
            continue
        reach("8_reward_risk", (s, j))
        out.append(
            {
                "t": t,
                "e": e,
                "entry": entry,
                "stop": stop,
                "tp1": tp1,
                "tp2": max(entry + rng, tp1),
                "val": prof["val"],
                "level": x,
                "s": s,
                "j": j,
                "sl": sl,
                "sh": sh,
                "retr": r,
                "pos_poc": pos,
                "rr": rr,
                "rs_pb": cl[t] / cl[j] - bench[t] / bench[j],
                "exits": simulate_exits_dema(op, lo, cl, e, stop, dm)
                if p.exit == "dema"
                else simulate_exits(
                    op,
                    hi,
                    lo,
                    cl,
                    piv,
                    e,
                    stop,
                    tp1,
                    max(entry + rng, tp1),
                    prof["val"],
                    p.time_stop,
                    p.k,
                ),
            }
        )
    return out


def strong_start_trade(
    op,
    lo,
    cl,
    hb,
    t,
    wait=10,
    horizon=None,
    strict=False,
    stop_mode="entry_bar",
    atr=None,
    or_bars=1,
):
    """Strong-start entry within `wait` sessions after a watchlist listing on day t.

    hb[b] is day b's intraday bars as rows (open, high, low, close), or None. The opening
    range is the first `or_bars` bars (1 hourly bar, or 4 fifteen-minute bars = first hour).
    Day b qualifies when it opens at or above the prior close and the opening range closes
    above the open. Entry: the first later bar whose high breaks the opening-range high,
    filled at max(that high, the bar's open). Exit: stop (live from the bar after entry;
    gaps fill at the open), else the close of day b + horizon, else the last close
    ("open_at_end"). Returns None when no entry triggers.

    stop_mode: "entry_bar" (entry bar's low), "session_low" (lowest low from the open
    through the entry bar), "prior_day_low", or "atr" (entry - atr[b - 1]). For the wider
    stops, an entry bar whose low reaches the stop counts as stopped in that bar.

    strict adds: open within [prior close, +3%]; open in the bottom 25% of the opening range;
    range close in its top 30% and >= 0.5% above the prior close; the break must come by
    the 12:15 bar on NSE (bar index 3 * or_bars).
    """
    for b in range(t + 1, min(t + wait + 1, len(cl))):
        h = hb[b]
        n = or_bars
        if h is None or len(h) <= n:
            continue
        o1, h1, l1, c1 = h[0, 0], h[:n, 1].max(), h[:n, 2].min(), h[n - 1, 3]
        if o1 < cl[b - 1] or c1 <= o1:
            continue
        rng = h1 - l1
        if strict and not (
            o1 <= cl[b - 1] * 1.03
            and rng > 0
            and o1 - l1 <= 0.25 * rng
            and c1 - l1 >= 0.70 * rng
            and c1 >= cl[b - 1] * 1.005
        ):
            continue
        last = min(len(h), 3 * n + 1) if strict else len(h)
        k = next((k for k in range(n, last) if h[k, 1] > h1), None)
        if k is None:
            continue
        entry = max(h1, h[k, 0])
        stop = {
            "entry_bar": h[k, 2],
            "session_low": h[: k + 1, 2].min(),
            "prior_day_low": lo[b - 1],
            "atr": entry - (atr[b - 1] if atr is not None else np.nan),
        }[stop_mode]
        if not stop < entry:
            continue
        out = {"e": b, "entry": entry, "stop": stop}
        if stop_mode != "entry_bar" and h[k, 2] <= stop:
            return {**out, "x": b, "exit": stop, "reason": "stop"}
        for o, _, low, _ in h[k + 1 :]:
            if o <= stop or low <= stop:
                return {**out, "x": b, "exit": min(o, stop), "reason": "stop"}
        if horizon == 0:
            return {**out, "x": b, "exit": cl[b], "reason": "time"}
        for d in range(b + 1, len(cl)):
            if op[d] <= stop or lo[d] <= stop:
                return {**out, "x": d, "exit": min(op[d], stop), "reason": "stop"}
            if horizon is not None and d == b + horizon:
                return {**out, "x": d, "exit": cl[d], "reason": "time"}
        return {**out, "x": len(cl) - 1, "exit": cl[-1], "reason": "open_at_end"}
    return None
