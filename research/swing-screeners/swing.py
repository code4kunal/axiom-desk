"""Published swing-trader scans on NSE. Rules and sources: README.md (pre-registered).
Reuses the price panel, size buckets and stats of research/strong-stock-backtest.
Run: python swing.py            (dev 2016-2023 + spent 2024-26 window, info only)
     ERA=early python swing.py BOOK [BOOK ...]   (2010-15 holdout, only for a dev passer)
"""

import importlib
import json
import os
import sys
from pathlib import Path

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
run = importlib.import_module("run")
dip = importlib.import_module("dip")
atr14 = importlib.import_module("hvrp").atr14

WINDOWS = {
    "dev": ("2016-01-01", "2023-12-31"),
    "spent_2024_26": ("2024-01-01", "2026-12-31"),
    "holdout_early": ("2010-04-01", "2015-12-31"),
}


def sma(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def kalman(x, length, R=0.01, Q=0.1):
    """Kalman Trend Levels [BigBeluga] filter, Pine as published (README variants 18-21)."""
    x = np.asarray(x, float)
    out, est, p, r = np.full(len(x), np.nan), np.nan, 1.0, R * length
    for i in range(len(x)):
        if np.isnan(est) and i > 0:
            est = x[i - 1]
        g = p / (p + r)
        est = est + g * (x[i] - est)
        p = (1 - g) * p + Q / length
        out[i] = est
    return out


def kal_up(x):
    return kalman(x, 50) > kalman(x, 150)


_KN = {}  # Nifty Kalman trend, computed once per panel (bench series -> trend)


def lag(x, k=1):
    out = np.full(len(x), np.nan)
    out[k:] = x[:-k]
    return out


# ---------------------------------------------------------------- exits


def run_exit(
    op,
    lo,
    cl,
    e,
    entry,
    stop,
    first_check,
    hold=None,
    trail=None,
    half_at=None,
    arm=None,
    arm_trail=None,
    wide=None,
    wide_trail=None,
):
    """Legs [(bar, price, frac, reason)] for a long entered on bar e.

    Stops are checked from bar first_check: open <= stop fills at the open, else low <= stop
    fills at the stop. hold: time exit at the close of session e+hold-1. trail: exit at the
    next open after the first close below trail[b]. half_at: sell half at the close of bar
    e+half_at, then move the stop on the rest to entry. arm: from the first close >= entry x
    (1 + arm), hold and trail give way to an exit at the next open after a close < arm_trail[b].
    wide: once armed, from the first close >= entry x (1 + wide) the trail becomes wide_trail.
    """
    legs, frac, pending, armed = [], 1.0, None, False
    for b in range(e, len(cl)):
        if pending:
            return [*legs, (b, op[b], frac, pending)]
        if b >= first_check:
            if b > e and op[b] <= stop:
                return [*legs, (b, op[b], frac, "stop")]
            if lo[b] <= stop:
                return [*legs, (b, stop, frac, "stop")]
        if half_at is not None and b == e + half_at and frac == 1.0:
            legs.append((b, cl[b], 0.5, "partial"))
            frac, stop = 0.5, max(stop, entry)
        if arm is not None and not armed and cl[b] >= entry * (1 + arm):
            armed, hold, trail = True, None, arm_trail
        if armed and wide is not None and trail is not wide_trail and cl[b] >= entry * (1 + wide):
            trail = wide_trail
        if hold is not None and b - e + 1 >= hold:
            return [*legs, (b, cl[b], frac, "time")]
        if trail is not None and b >= first_check and cl[b] < trail[b]:
            pending = ("trail_wide" if trail is wide_trail else "trail_ema") if armed else "trail"
    return [*legs, (len(cl) - 1, cl[-1], frac, "open_at_end")]


def run_pyr(op, hi, lo, cl, e, entry, stop, sma10, sma20, max_adds=2, gap=5):
    """Variant 13 legs: 1/3 off at +1R then breakeven, up to 2 adds of 0.5x on new 20-session
    closing highs above SMA10 (frac < 0 is a buy), SMA20 trail on the rest. README has the rules.
    """
    one_r = entry + (entry - stop)
    legs, booked, adds, last_add, pending, add_next = [], False, 0, -(10**9), None, False
    for b in range(e, len(cl)):
        if pending:
            return [*legs, (b, op[b], 1.0, pending)]
        if add_next:
            add_next = False
            if op[b] > stop:
                legs.append((b, op[b], -0.5, "add"))
                adds, last_add = adds + 1, b
                stop = max(stop, lo[max(b - 5, 0) : b].min())
        if b > e and op[b] <= stop:
            return [*legs, (b, op[b], 1.0, "stop")]
        if lo[b] <= stop:
            return [*legs, (b, stop, 1.0, "stop")]
        if not booked and hi[b] >= one_r:
            legs.append((b, max(op[b], one_r), 1 / 3, "partial"))
            booked, stop = True, max(stop, entry)
        if cl[b] < sma20[b]:
            pending = "trail"
            continue
        if (
            booked
            and adds < max_adds
            and b + 1 - last_add >= gap
            and b >= 20
            and cl[b] > cl[b - 20 : b].max()
            and cl[b] > sma10[b]
        ):
            add_next = True
    return [*legs, (len(cl) - 1, cl[-1], 1.0, "open_at_end")]


# ---------------------------------------------------------------- signal rules
# Each rule takes per-ticker arrays (o, h, lo, c, v as float numpy) and returns a boolean
# array over signal bars t. Conditions dated t-1 use lag(); README gives the exact rules.


def sb4(a):
    c, v = a["c"], a["v"]
    return (c / lag(c) >= 1.04) & (v > lag(v)) & (v > 1e5)


def sbmb(a):
    h, lo, c = a["h"], a["l"], a["c"]
    rng = h - lo
    near_high = (c - lo) >= 0.7 * rng
    quiet_prev = (lag(c) < lag(c, 2)) | (lag(rng) < lag(sma(rng, 20)))
    up3 = (lag(c) > lag(c, 2)) & (lag(c, 2) > lag(c, 3)) & (lag(c, 3) > lag(c, 4))
    r = np.abs(c / lag(c) - 1)
    no_burst = np.fmax(np.fmax(lag(r), lag(r, 2)), lag(r, 3)) < 0.04
    return sb4(a) & near_high & (rng > 0) & quiet_prev & ~up3 & no_burst


def sbep(a):
    c, v = a["c"], a["v"]
    return (c / lag(c) > 1.04) & (v > 3 * lag(sma(v, 50))) & (v >= 3e5)


def qmep(a):
    o, c, v = a["o"], a["c"], a["v"]
    return (
        (o >= 1.10 * lag(c)) & (v >= 3 * lag(sma(v, 50))) & (lag(c) <= 1.20 * lag(c, 127)) & (c > o)
    )


def mix_ep(a):
    """Variant 7: Stockbee EP scan plus Qullamaggie's no-prior-rally filter."""
    c = a["c"]
    return sbep(a) & (lag(c) <= 1.20 * lag(c, 127))


def mixr(a):
    """Variant 12: MIX only while Nifty trends up (close > SMA50, SMA50 rising over 10 bars)."""
    return mix_ep(a) & a["regime"]


def gated(rule, key):
    return lambda a: rule(a) & a[key]


def jshot(a):
    h, lo, c, v = a["h"], a["l"], a["c"], a["v"]
    atr = atr14(h, lo, c)
    hi5 = pd.Series(h).rolling(5).max().to_numpy()
    s200 = sma(c, 200)
    screen = (
        (c / lag(c, 20) > 1.30)
        & (np.abs(c / lag(c, 5) - 1) <= 0.10)
        & (sma(h / lo - 1, 5) > 0.03)
        & (sma(v, 60) > 3e5)
        & (v > 1e5)
        & ((c - sma(c, 50)) / atr <= 4)
        & (s200 >= lag(s200, 20))
    )
    return (
        (lag(screen.astype(float)) == 1)
        & (c > lag(hi5))
        & (v >= 1.5 * lag(sma(v, 50)))
        & (c - lo <= 0.6 * atr)
    )


def span(h, lo, x0, x1):
    return h[x0:x1].max() - lo[x0:x1].min()


def qmbo_setup(a, t):
    """Pivot H if bar t-1 closes a Qullamaggie breakout base, else None (README book 4)."""
    h, lo, c = a["h"], a["l"], a["c"]
    s = t - 1
    if s < 80 or not a["adr20"][s] >= 0.05:
        return None
    s10, s20 = a["sma10"], a["sma20"]
    if not (c[s] > s20[s] and s10[s] > s10[s - 5] and s20[s] > s20[s - 5]):
        return None
    w0 = t - 40
    j = w0 + int(np.argmax(h[w0:t]))
    if not 10 <= t - j <= 40:
        return None
    H = h[j]
    if 1.30 * lo[j - 30 : j + 1].min() > H:
        return None
    base = lo[j + 1 : t]
    half = len(base) // 2
    if not base[half:].min() > base[:half].min():
        return None
    if not span(h, lo, t - 5, t) < span(h, lo, j, j + 5):
        return None
    return H


# ---------------------------------------------------------------- signal table


BOOKS = {
    # name: (rule, entry, exit kwargs, sizing)
    "SB4": (sb4, "next_open", dict(hold=5), "fixed"),
    "SBMB": (sbmb, "next_open", dict(hold=5), "fixed"),
    "SBEP": (sbep, "next_open", dict(hold=60), "fixed"),
    "QMBO": (None, "stop_at_pivot", dict(trail="sma10", half_at=3), "risk"),
    "QMEP": (qmep, "close", dict(trail="sma20"), "risk"),
    "JSHOT": (jshot, "close", dict(trail="sma10"), "fixed"),
    "MIX": (mix_ep, "next_open", dict(trail="sma20"), "risk"),
    "SB4C": (sb4, "close", dict(hold=5), "fixed"),
    "SBMBC": (sbmb, "close", dict(hold=5), "fixed"),
    "SBEPC": (sbep, "close", dict(hold=60), "fixed"),
    "QMBOB": (None, "stop_at_pivot", dict(trail="sma10", half_at=3), "risk"),
    "MIXR": (mixr, "next_open", dict(trail="sma20"), "risk"),
    "PYR": (mixr, "next_open", {}, "risk"),
    "SB4CE": (sb4, "close", dict(hold=5, arm=0.05, arm_trail="ema20"), "fixed"),
    "SBMBCE": (sbmb, "close", dict(hold=5, arm=0.05, arm_trail="ema20"), "fixed"),
    "SBEPCE": (sbep, "close", dict(hold=60, arm=0.05, arm_trail="ema20"), "fixed"),
    "MIXRE": (mixr, "next_open", dict(trail="sma20", arm=0.05, arm_trail="ema20"), "risk"),
}
for _p in ("SB4CE", "SBEPCE"):
    for _k in ("kn", "ks"):
        BOOKS[_p + _k.upper()] = (gated(BOOKS[_p][0], _k), *BOOKS[_p][1:])
_W = dict(wide=0.20, wide_trail="sma50")  # variants 22-25
_H = dict(hold=20)
for _n, _p, _ex in (
    ("SB4CEKNH", "SB4CEKN", _H),
    ("SB4CEKNW", "SB4CEKN", _W),
    ("SB4CEKNHW", "SB4CEKN", {**_H, **_W}),
    ("SBEPCEKNW", "SBEPCEKN", _W),
):
    _r, _e, _x, _s = BOOKS[_p]
    BOOKS[_n] = (_r, _e, {**_x, **_ex}, _s)

REFORM = ""  # 26-39, README rule: best of 22-24 (HW, Calmar 0.217) did not beat SB4CEKN (0.219)
_ARM = dict(arm=0.05, arm_trail="ema20")
for _n, _p in (
    ("SB4", "SB4C"),
    ("SBMB", "SBMBC"),
    ("SBEP", "SBEPC"),
    ("QMBO", "QMBOB"),
    ("QMEP", "QMEP"),
    ("JSHOT", "JSHOT"),
    ("MIX", "MIX"),
):
    _r, _e, _x, _s = BOOKS[_p]
    _x = {**_x, **_ARM, **(_W if "W" in REFORM else {})}
    if "H" in REFORM and _x.get("hold") == 5:
        _x["hold"] = 20
    for _name, _xx in (("R" + _n, _x), ("R" + _n + "KN", {**_x, "gate": "kn"})):
        if not any(v[:2] == (_r, _e) and v[2] == _xx for v in BOOKS.values()):
            BOOKS[_name] = (_r, _e, _xx, _s)  # skip books already run (SB4CE, SBMBCE, SBEPCE...)


def arrays(P, tk):
    m = P["c"][tk].notna() & P["o"][tk].notna() & P["h"][tk].notna() & P["l"][tk].notna()
    a = {f: P[f][tk][m].to_numpy(float) for f in ("o", "h", "l", "c", "v")}
    a["v"] = np.nan_to_num(a["v"])
    a["dates"] = P["c"].index[m]
    a["ok"] = P["ok"][tk][m].to_numpy(bool)
    a["rs"] = P["rs_rank"][tk][m].to_numpy(float)
    a["sma10"], a["sma20"] = sma(a["c"], 10), sma(a["c"], 20)
    a["ema20"] = ema(a["c"], 20)
    a["sma50"] = sma(a["c"], 50)
    a["adr20"] = sma(a["h"] / a["l"] - 1, 20)
    b = P["bench"]
    s50 = b.rolling(50).mean()
    a["regime"] = (
        ((b > s50) & (s50 > s50.shift(10))).reindex(a["dates"], fill_value=False).to_numpy(bool)
    )
    if _KN.get("b") is not b:  # holds b, so a new panel (live server) never reuses a stale id
        bb = b.dropna()
        _KN.update(b=b, kn=pd.Series(kal_up(bb.to_numpy()), bb.index))
    a["kn"] = _KN["kn"].reindex(a["dates"], fill_value=False).to_numpy(bool)
    a["ks"] = kal_up(a["c"])
    return a


def book_trades(a, book):
    """Positions for one ticker: dicts with signal bar t, entry bar e, entry, stop, exit legs."""
    rule, entry_kind, ex, _ = BOOKS[book]
    o, h, lo, c = a["o"], a["h"], a["l"], a["c"]
    trail = a[ex["trail"]] if "trail" in ex else None
    gate = ex.get("gate")  # variants 26-39: entry gate on any book, QMBO included
    kw = {
        k: (a[v] if k.endswith("_trail") else v)
        for k, v in ex.items()
        if k not in ("trail", "gate")
    }
    n, out, busy = len(c), [], -1
    with np.errstate(divide="ignore", invalid="ignore"):
        fire = rule(a) if rule else None
    for t in range(252, n - 1):
        if t <= busy or not a["ok"][t] or (gate and not a[gate][t]):
            continue
        if rule is None:  # QMBO family
            H = qmbo_setup(a, t)
            if H is None or h[t] < H:
                continue
            e, entry = t, max(o[t], H)
            cap = entry * (1 - a["adr20"][t - 1])
            if book != "QMBO" and o[t] < H:  # best order: the low printed before the breakout
                stop = max(lo[t], cap)
                if c[t] < stop:  # the close is after the entry, so the stop was hit
                    legs = [(t, stop, 1.0, "stop")]
                else:
                    legs = run_exit(o, lo, c, e, entry, stop, t + 1, trail=trail, **kw)
            elif lo[t] < cap:
                stop, legs = cap, [(t, cap, 1.0, "stop")]
            elif lo[t] >= entry:
                continue  # no stop distance
            else:
                stop = lo[t]
                legs = run_exit(o, lo, c, e, entry, stop, t + 1, trail=trail, **kw)
            rs = a["rs"][t - 1]
        else:
            if not fire[t]:
                continue
            stop = lo[t]
            e, entry = (t + 1, o[t + 1]) if entry_kind == "next_open" else (t, c[t])
            if book == "PYR":
                stop = max(stop, entry * (1 - a["adr20"][t]))  # loss capped at about 1 ADR
            if entry <= stop:
                continue
            if book == "PYR":
                legs = run_pyr(o, h, lo, c, e, entry, stop, a["sma10"], a["sma20"])
            else:
                legs = run_exit(o, lo, c, e, entry, stop, t + 1, trail=trail, **kw)
            rs = a["rs"][t]
        busy = legs[-1][0]
        out.append(dict(t=t, e=e, entry=entry, stop=stop, legs=legs, rs=rs))
    return out


def signals(P, book):
    bucket = dip.size_bucket(P)
    rows = []
    for tk in P["tick"]:
        a = arrays(P, tk)
        if len(a["c"]) < 300:
            continue
        d = a["dates"]
        for p in book_trades(a, book):
            rows.append(
                {
                    "ticker": tk,
                    "book": book,
                    "signal_date": d[p["t"]],
                    "entry_date": d[p["e"]],
                    "exit_date": d[p["legs"][-1][0]],
                    "entry": p["entry"],
                    "stop": p["stop"],
                    "legs": [(d[b], px, f, why) for b, px, f, why in p["legs"]],
                    "reason": p["legs"][-1][3],
                    "rs": np.nan_to_num(p["rs"]),
                    "bucket": bucket.at[d[p["t"]], tk],
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- portfolio


def portfolio(
    P,
    sig,
    start,
    end,
    sizing="fixed",
    max_pos=10,
    weight=0.10,
    risk=0.005,
    cap=0.20,
    max_new=None,
    add_cap=0.30,
):
    """dip.portfolio with partial-exit legs and risk-based sizing; one trade row per position."""
    cfg = run.MARKETS["india"]
    c = P["c"].ffill()
    dates = c.index[(c.index >= start) & (c.index <= end)]
    by_day = {d: g.sort_values("rs", ascending=False) for d, g in sig.groupby("entry_date")}
    cash, eq_prev, held, trades, curve, expo = run.CAPITAL, run.CAPITAL, {}, [], [], []
    for d in dates:
        new = 0
        for _, r in by_day.get(d, pd.DataFrame()).iterrows():
            if r.ticker in held or len(held) >= max_pos or (max_new and new >= max_new):
                continue
            fill = r.entry * (1 + cfg["slip"])
            budget = weight * eq_prev
            if sizing == "risk":
                budget = min(risk * eq_prev / (r.entry - r.stop) * r.entry, cap * eq_prev)
            qty = np.floor(min(budget, cash / 1.002) / fill)
            if qty < 1:
                continue
            cost = qty * fill + cfg["fees"]("buy", qty * fill)
            cash -= cost
            held[r.ticker] = {"r": r, "qty": qty, "left": qty, "cost": cost, "net": 0.0}
            new += 1
        for tk in list(held):
            pos = held[tk]
            legs = pos["r"].legs
            for k, (ld, px, frac, why) in enumerate(legs):
                if ld != d or pos["left"] == 0:
                    continue
                if why == "open_at_end" and d == dates[-1]:
                    continue  # still open on the last session: marked, not closed
                if frac < 0:  # pyramid add: buy, capped by position size and cash
                    fill = px * (1 + cfg["slip"])
                    room = max(add_cap * eq_prev - pos["left"] * c.at[d, tk], 0.0)
                    q = min(np.floor(pos["qty"] * -frac), np.floor(min(room, cash / 1.002) / fill))
                    if q >= 1:
                        cost = q * fill + cfg["fees"]("buy", q * fill)
                        cash -= cost
                        pos["left"] += q
                        pos["cost"] += cost
                    continue
                q = pos["left"] if k == len(legs) - 1 else np.floor(pos["qty"] * frac)
                f = px * (1 - cfg["slip"])
                net = q * f - cfg["fees"]("sell", q * f)
                cash += net
                pos["left"] -= q
                pos["net"] += net
            if pos["left"] == 0:
                held.pop(tk)
                r = pos["r"]
                trades.append(
                    {
                        **r.drop("legs").to_dict(),
                        "qty": pos["qty"],
                        "pnl": pos["net"] - pos["cost"],
                        "ret_pct": 100 * (pos["net"] / pos["cost"] - 1),
                    }
                )
        eq_prev = cash + sum(p["left"] * c.at[d, k] for k, p in held.items())
        curve.append(eq_prev)
        expo.append(1 - cash / eq_prev)
    eq = pd.Series(curve, index=dates)
    eq.attrs["exposure_pct"] = round(100 * float(np.mean(expo)), 1) if expo else 0.0
    return eq, pd.DataFrame(trades)


def mix(tr):
    """Share of positions per size bucket and whether L, M and S each reach 10%."""
    share = tr.bucket.value_counts(normalize=True).round(3).to_dict() if len(tr) else {}
    return share, all(share.get(b, 0) >= 0.10 for b in "LMS")


def gate(s, mix_ok):
    g = {
        "mean_ret>0": (s["mean_ret_pct"] or 0) > 0,  # momentum gate 2026-11-19: replaces win > 80
        "cagr>20": s["cagr_pct"] > 20,
        "cagr>=2x_nifty": s["cagr_pct"] >= 2 * s["bench_cagr_pct"],
        "calmar>=1.75": (s["calmar"] or 0) >= 1.75,
        "mix": mix_ok,
    }
    return {k: bool(v) for k, v in g.items()}  # np.bool_ would serialize as the string "False"


def new_cap(book):
    """Jeff Sun's max 3 new names a day, on every JSHOT book."""
    return 3 if "JSHOT" in book else None


def evaluate(P, book, sig, window, sizing=None, max_new=None):
    a, b = WINDOWS[window]
    sizing = sizing or BOOKS[book][3]
    max_new = max_new or new_cap(book)
    eq, tr = portfolio(P, sig, pd.Timestamp(a), pd.Timestamp(b), sizing=sizing, max_new=max_new)
    s = dip.stats(eq, tr, P["bench"])
    share, ok = mix(tr)
    n_sig = int(((sig.entry_date >= a) & (sig.entry_date <= b)).sum()) if len(sig) else 0
    s["mean_ret_pct"] = round(float(tr.ret_pct.mean()), 3) if len(tr) else None
    s.update(mix=share, gate=gate(s, ok), signals=n_sig)
    s["pass"] = all(s["gate"].values())
    return s, eq, tr


KEYS = (
    "signals",
    "trades",
    "win_rate_pct",
    "mean_ret_pct",
    "cagr_pct",
    "max_dd_pct",
    "calmar",
    "bench_cagr_pct",
    "exposure_pct",
    "mix",
    "pass",
)


def main(books, windows):
    os.chdir(SSB)  # run.prepare reads data/ relative to its folder
    P = run.prepare("nse_all")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    tag = run.ERA or "main"
    path = out / f"metrics_{tag}.json"
    res = json.loads(path.read_text()) if path.exists() else {}
    for book in books:
        sig = signals(P, book)
        for w in windows:
            s, _eq, tr = evaluate(P, book, sig, w)
            res[f"{book}|{w}"] = s
            tr.to_csv(out / f"trades_{book}_{w}.csv", index=False)
            print(book, w, {k: s[k] for k in KEYS}, flush=True)
        path.write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    if run.ERA == "early":
        main(sys.argv[1:], ["holdout_early"])
    else:
        main(sys.argv[1:] or list(BOOKS), ["dev", "spent_2024_26"])
