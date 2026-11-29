"""GKP-D: GARP + Kalman Pullback, DAILY PROXY of the GARP_Kalman_Complete_Strategy spec.

Not the spec strategy (spec s13: a proxy carries another name). Deviations: README.md.
Run (from the worktree root):
  uv run --no-project --with-requirements $SSB/requirements.txt python research/garp-kalman/gkp.py
"""

import importlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
WT = Path("/Users/kunalsaxena/Desktop/axiom-desk/.claude/worktrees")
# shortcut: engines live on unmerged research branches; vendor them if this merges
SSB = Path(os.environ.get("SSB", WT / "magical-wiles-d22406/research/strong-stock-backtest"))
GARP = Path(os.environ.get("GARP", WT / "garp-screener-backtest-3fc2d0/research/garp"))
SWING = Path(os.environ.get("SWING", WT / "upbeat-hermann-e35a41/research/swing-screeners"))

CAPITAL = 1_000_000.0  # spec s2: INR 10,00,000
SLIP = 0.0015  # spec s14 baseline, per side
RISK, MAX_POS, POS_CAP, SEC_CAP, GROSS, HEAT = 0.0075, 15, 0.07, 0.30, 0.90, 0.08
MAX_STOP, LIQ = 0.08, 0.05  # skip stops wider than 8%; fill <= 5% of 20d median traded value
MAX_DAY, MAX_WEEK, WATCH = 2, 3, 20
TP1_R, TP2_R, MIN_SWING_R = 1.5, 2.5, 1.0
WINDOWS = {"dev": ("2020-07-01", "2023-12-31"), "spent_2024_26": ("2024-01-01", "2026-11-13")}
VARIANTS = {
    "A": dict(),  # full proxy
    "E": dict(gate=False),  # no market gate
    "G": dict(partials=False),  # no partial profits, full-position trail
    "H": dict(qtr=False),  # no quarterly-profit gate
    "W": dict(watch=None),  # every GARP passer on the watchlist, no top-20 cut
    "U": dict(watch=None, universe="all"),  # every liquid NSE stock, no fundamental screen
}


def ema(df, n):
    return df.ewm(span=n, adjust=False, min_periods=n).mean()


def atr(h, lo, c, n=14):
    pc = c.shift()
    tr = np.maximum(h - lo, np.maximum((h - pc).abs(), (lo - pc).abs()))
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def kal(c, length, kalman):
    out = pd.DataFrame(np.nan, c.index, c.columns)
    for tk in c.columns:
        x = c[tk].dropna()
        if len(x) > 150:
            k = kalman(x.to_numpy(float), length)
            k[:150] = np.nan  # warmup
            out.loc[x.index, tk] = k
    return out


def run_len(b):
    """Consecutive-True count per column, resetting on False."""
    b = b.astype(int)
    return b.groupby((b == 0).cumsum()).cumsum() if isinstance(b, pd.Series) else b.apply(run_len)


def screen(long, dates, tickers, qtr=True):
    """-> (pass panel on screen dates, passer rows). qtr=False drops the quarterly-profit leg."""
    d = long.copy()
    if not qtr:
        d["pass"] = (
            (d.mcap > 1000)
            & (d.sales > 1000)
            & (d.peg > 0)
            & (d.peg < 2)
            & (d.g1 > 0.15)
            & (d.s3 > 0.15)
            & (d.s5 > 0.15)
            & (d.e3 > 0.15)
            & (d.e5 > 0.15)
        )
    pas = d.pivot(index="date", columns="ticker", values="pass").reindex(dates)
    pas = pas.reindex(columns=tickers).fillna(False).astype(bool)
    return pas, d[d["pass"]]


def _pct(s):
    return s.rank(pct=True)


def score(passers, rs63_row):
    """Spec s5 score for the passers on one screen date -> Series ticker->score, best first."""
    p = passers.set_index("ticker")
    rs = _pct(rs63_row.reindex(p.index)).fillna(0)
    sales = (_pct(p.g1) + _pct(p.s3) + _pct(p.s5)) / 3
    eps = (_pct(p.e3) + _pct(p.e5)) / 2
    s = 0.40 * rs + 0.25 * sales + 0.20 * eps + 0.15 * _pct(-p.peg)
    return s.sort_index().sort_values(ascending=False, kind="stable")  # deterministic ties


def market_gate(P):
    """Spec s12 proposed baseline, VIX veto omitted (no series). Bool Series on dates."""
    c, ok, idx = P["c"], P["ok"], P["idx"]
    e50, e200 = idx.ewm(span=50, adjust=False).mean(), idx.ewm(span=200, adjust=False).mean()
    n = ok.sum(1).clip(lower=1)
    above = ((c > c.rolling(50).mean()) & ok).sum(1) / n
    breadth = (above >= 0.40) | (above > above.shift(5))
    decl_veto = (((c < c.shift()) & ok).sum(1) / n > 0.60).rolling(3).sum() == 3
    nh = ((c >= c.rolling(252).max()) & ok).sum(1)
    nl = ((c <= c.rolling(252).min()) & ok).sum(1)
    nl_veto = (nl > nh).rolling(5).sum() == 5
    return (idx > e50) & breadth & ~((idx < e50) & (idx < e200)) & ~decl_veto & ~nl_veto


def indicators(P, cols, kalman):
    c, h, lo, v = (P[k][cols] for k in ("c", "h", "l", "v"))
    X = dict(
        kf=kal(c, 50, kalman),
        ks=kal(c, 150, kalman),
        e20=ema(c, 20),
        e50=ema(c, 50),
        e200=ema(c, 200),
        atr=atr(h, lo, c),
        vavg=v.shift().rolling(20).mean(),
        plow=lo.rolling(5).min(),
        swing=h.shift().rolling(20).max(),
    )
    idx = P["idx"]
    r63 = c / c.shift(63)
    X["rs63"] = r63.div(idx / idx.shift(63), axis=0) - 1  # spec App. A corrected RS
    sec = pd.Series({t: P["sectors"].get(t, "Unknown") for t in cols})
    ret = (r63 - 1).where(P["ok"][cols])
    srs = pd.DataFrame(np.nan, c.index, cols)
    for s, g in sec.groupby(sec):
        if s != "Unknown":
            med = ret[g.index].median(axis=1)
            srs[g.index] = r63[g.index].div(1 + med, axis=0) - 1
    X["sec_neg10"] = run_len(srs < 0) >= 10  # NaN (Unknown sector) -> False, rule off
    hi63 = (c >= c.rolling(63).max()).astype(float).rolling(10).max() > 0
    X["perm"] = (
        (X["kf"] > X["ks"])
        & (c > X["ks"])
        & (c > X["e50"])
        & ((c > X["e200"]) | hi63)
        & (X["rs63"] > 0)
    )
    X["below50_2"] = (c < X["e50"]) & (c.shift() < X["e50"].shift())
    return X


def simulate(P, X, pas, scores, gate, a, b, fees, partials=True, use_gate=True, watch=WATCH):
    """Daily event loop. Returns (equity Series, positions DataFrame, fills DataFrame)."""
    c, o, h, lo = (P[k][pas.columns] for k in ("c", "o", "h", "l"))
    tv20 = P["tv20"][pas.columns]
    dates = c.index[(c.index >= a) & (c.index <= b)]
    sdates = pas.index
    cash, pos, pending_in, pending_out = CAPITAL, {}, [], {}
    eq_hist, closed, fills, week_n, last_eq = {}, [], [], {}, CAPITAL
    sec = {t: P["sectors"].get(t, "Unknown") for t in pas.columns}

    def sell(tk, q, px, d, why):
        nonlocal cash
        p = pos[tk]
        q = min(q, p["qty"])
        if q <= 0:
            return
        val = q * px * (1 - SLIP)
        f = fees("sell", val)
        cash += val - f
        p["proceeds"] += val - f
        p["qty"] -= q
        fills.append(dict(date=d, ticker=tk, side="sell", qty=q, px=px, fee=f, why=why))
        if p["qty"] == 0:
            p.update(exit_date=d, why=why)
            closed.append(pos.pop(tk))

    for d in dates:
        # 1. scheduled exits at the open (deferred while no open: suspended/stale)
        for tk, (q, why) in list(pending_out.items()):
            if tk not in pos:
                pending_out.pop(tk)
            elif not np.isnan(o.at[d, tk]):
                sell(tk, pos[tk]["qty"] if q is None else q, o.at[d, tk], d, why)
                pending_out.pop(tk)
        # 2. scheduled entries at the open, best monthly score first
        wk, n_day = d.isocalendar()[:2], 0
        for s in sorted(pending_in, key=lambda s: (-s["score"], s["tk"])):
            tk, op, pv = s["tk"], o.at[d, s["tk"]], s["prev"]
            if tk in pos or np.isnan(op) or n_day >= MAX_DAY or week_n.get(wk, 0) >= MAX_WEEK:
                continue
            if len(pos) >= MAX_POS or op > s["ref"] + 1.5 * s["atr"]:
                continue  # chase limit
            px = op * (1 + SLIP)
            R = px - s["stop"]
            if R <= 0 or R / px > MAX_STOP:
                continue
            mark = {t: np.nan_to_num(c.at[pv, t], nan=p["entry"]) for t, p in pos.items()}
            heat = sum(max(mark[t] - p["stop"], 0) * p["qty"] for t, p in pos.items())
            gross = sum(mark[t] * p["qty"] for t, p in pos.items())
            unk = sec[tk] == "Unknown"
            secv = sum(mark[t] * p["qty"] for t, p in pos.items() if sec[t] == sec[tk])
            room = min(
                POS_CAP * last_eq,
                GROSS * last_eq - gross,
                np.inf if unk else SEC_CAP * last_eq - secv,
                LIQ * tv20.at[pv, tk],
                cash - 100.0,
            )
            q = int(min(RISK * last_eq / R, (HEAT * last_eq - heat) / R, room / px))
            if q <= 0:
                continue
            f = fees("buy", q * px)
            if q * px + f > cash:
                continue
            cash -= q * px + f
            tp1 = px + TP1_R * R
            if s["swing"] >= px + MIN_SWING_R * R:
                tp1 = min(tp1, s["swing"])
            pos[tk] = dict(
                ticker=tk,
                entry_date=d,
                entry=px,
                stop=s["stop"],
                R=R,
                qty=q,
                qty0=q,
                tp1=tp1,
                tp2=px + TP2_R * R,
                tp1_hit=False,
                tp2_hit=False,
                held=0,
                cost=q * px + f,
                proceeds=0.0,
                cut10=False,
                sector=sec[tk],
            )
            fills.append(dict(date=d, ticker=tk, side="buy", qty=q, px=op, fee=f, why="entry"))
            n_day += 1
            week_n[wk] = week_n.get(wk, 0) + 1
        pending_in = []
        # 3. intraday: stop first (conservative intrabar order), then targets
        for tk in list(pos):
            p = pos[tk]
            hh, ll, op = h.at[d, tk], lo.at[d, tk], o.at[d, tk]
            if np.isnan(hh):
                continue
            if ll <= p["stop"]:
                sell(tk, p["qty"], min(op, p["stop"]), d, "stop")  # gap below stop fills at open
                continue
            if not p["tp1_hit"] and hh >= p["tp1"]:
                p["tp1_hit"] = True
                p["stop"] = max(p["stop"], p["entry"])  # break-even after TP1
                if partials:
                    sell(tk, round(0.4 * p["qty0"]), max(op, p["tp1"]), d, "tp1")
            if tk in pos and p["tp1_hit"] and not p["tp2_hit"] and hh >= p["tp2"]:
                p["tp2_hit"] = True
                if partials:
                    sell(tk, round(0.4 * p["qty0"]), max(op, p["tp2"]), d, "tp2")
        # 4. close: mark, then exit/entry signals for the next open
        mv = sum(np.nan_to_num(c.at[d, t], nan=pos[t]["entry"]) * pos[t]["qty"] for t in pos)
        last_eq = eq_hist[d] = cash + mv
        for tk, p in pos.items():
            p["held"] += 1
            cl = c.at[d, tk]
            if np.isnan(cl):
                continue
            why = None
            if not X["kf"].at[d, tk] > X["ks"].at[d, tk]:
                why = "kalman_bear"
            elif X["below50_2"].at[d, tk]:
                why = "2x_below_ema50"
            elif d in sdates and not pas.at[d, tk]:
                why = "screen_fail"
            elif X["sec_neg10"].at[d, tk]:
                why = "sector_rs_neg10"
            elif (p["tp2_hit"] or (not partials and p["tp1_hit"])) and (
                cl < X["e20"].at[d, tk] or cl < X["ks"].at[d, tk]
            ):
                why = "trail"
            elif not p["tp1_hit"] and p["held"] >= 20:
                why = "time20"
            if why:
                pending_out[tk] = (None, why)
            elif not p["tp1_hit"] and p["held"] == 10 and not p["cut10"]:
                p["cut10"] = True
                pending_out[tk] = (p["qty"] - p["qty"] // 2, "time10_half")
        sd = sdates[sdates < d]  # screen at a month-end close is effective from the next session
        if not len(sd) or (use_gate and not gate.get(d, False)) or sd[-1] not in scores:
            continue
        sc = scores[sd[-1]]
        for tk in sc.index[:watch]:
            if tk in pos or not P["ok"].at[d, tk] or not X["perm"].at[d, tk]:
                continue
            cl, ll, kf = c.at[d, tk], lo.at[d, tk], X["kf"].at[d, tk]
            refs = [r for r in (X["e20"].at[d, tk], kf) if ll <= r < cl]  # touch + reclaim
            if not refs or cl <= kf or not P["v"].at[d, tk] >= 1.2 * X["vavg"].at[d, tk]:
                continue
            at = X["atr"].at[d, tk]
            pending_in.append(
                dict(
                    tk=tk,
                    ref=max(refs),
                    atr=at,
                    prev=d,
                    score=sc[tk],
                    stop=min(X["plow"].at[d, tk], kf) - 0.25 * at,
                    swing=X["swing"].at[d, tk],
                )
            )
    eq = pd.Series(eq_hist)
    for tk, p in pos.items():  # open at end: marked at last close, no exit cost
        p.update(exit_date=None, why="open_at_end")
        p["proceeds"] += p["qty"] * c[tk].loc[:b].ffill().iloc[-1]
        closed.append(p)
    return eq, pd.DataFrame(closed), pd.DataFrame(fills)


def cash_series(eq, fl):
    """Daily cash balance reconstructed from fills."""
    flow = pd.Series(0.0, eq.index)
    if len(fl):
        buy = fl.side == "buy"
        val = fl.qty * fl.px * np.where(buy, 1 + SLIP, 1 - SLIP)
        f = (np.where(buy, -1, 1) * val - fl.fee).groupby(fl.date).sum()
        flow = flow.add(f.reindex(eq.index, fill_value=0.0))
    return CAPITAL + flow.cumsum()


def stats(eq, tr, fl, bench, perf):
    st = perf(eq)
    bn = perf(CAPITAL * bench / bench.iloc[0])
    has = len(tr) > 0
    ret = tr.proceeds / tr.cost - 1 if has else pd.Series(dtype=float)
    r_mult = (tr.proceeds - tr.cost) / (tr.R * tr.qty0) if has else pd.Series(dtype=float)
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    sells = fl[fl.side == "sell"] if len(fl) else fl
    return dict(
        cagr_pct=st["cagr_pct"],
        max_dd_pct=st["max_dd_pct"],
        calmar=st["calmar"],
        positions=len(tr),
        win_pct=round(float((ret > 0).mean() * 100), 1) if has else None,
        mean_ret_pct=round(float(ret.mean() * 100), 2) if has else None,
        avg_R=round(float(r_mult.mean()), 2) if has else None,
        exposure_pct=round(float(100 * (1 - cash_series(eq, fl).div(eq).mean())), 1),
        fees_inr=round(float(fl.fee.sum()), 0) if len(fl) else 0,
        sell_turnover_x_yr=round(float((sells.qty * sells.px).sum() / eq.mean() / yrs), 2)
        if len(fl)
        else 0,
        exits=tr.why.value_counts().to_dict() if has else {},
        nifty=dict(cagr=bn["cagr_pct"], dd=bn["max_dd_pct"], calmar=bn["calmar"]),
    )


def gate_check(s):
    """Swing-book gate: mean ret > 0, CAGR > 20 and >= 2x Nifty, Calmar >= 1.75."""
    n = s["nifty"]["cagr"]
    return bool(
        (s["mean_ret_pct"] or -1) > 0
        and s["cagr_pct"] > 20
        and s["cagr_pct"] >= 2 * max(n, 0)
        and s["calmar"] >= 1.75
    )


def main():
    os.chdir(SSB)
    sys.path[:0] = [str(SSB), str(GARP), str(SWING)]
    run, garp, bt = (importlib.import_module(m) for m in ("run", "garp", "bt"))
    kalman = importlib.import_module("swing").kalman
    P = run.prepare("nse_all")
    me = bt.month_ends(P["c"].index, pd.Timestamp("2020-01-01"))
    _, long = garp.screen_panel(garp.load_all(), P["c"], me)
    only = sys.argv[1:] or list(VARIANTS)
    every = any(VARIANTS[n].get("universe") == "all" for n in only)
    cols = sorted(P["c"].columns if every else set(long.ticker) & set(P["c"].columns))
    X = indicators(P, cols, kalman)
    gate = market_gate(P).to_dict()
    out, res = HERE / "results", {}
    out.mkdir(exist_ok=True)
    for name in only:
        cfg = VARIANTS[name]
        pas, passers = screen(long, me, cols, qtr=cfg.get("qtr", True))
        scores = {d: score(g, X["rs63"].loc[d]) for d, g in passers.groupby("date")}
        if cfg.get("universe") == "all":  # no screen: never screen-fails; priority = RS63
            pas = pd.DataFrame(True, me, cols)
            ok = P["ok"][cols]
            scores = {
                d: X["rs63"]
                .loc[d][ok.loc[d]]
                .dropna()
                .sort_index()
                .sort_values(ascending=False, kind="stable")
                for d in me
            }
        for w, (a, b) in WINDOWS.items():
            eq, tr, fl = simulate(
                P,
                X,
                pas,
                scores,
                gate,
                pd.Timestamp(a),
                pd.Timestamp(b),
                run.india_fees,
                partials=cfg.get("partials", True),
                use_gate=cfg.get("gate", True),
                watch=cfg.get("watch", WATCH),
            )
            s = stats(eq, tr, fl, P["bench"].reindex(eq.index), run.perf)
            s["pass_gate"] = gate_check(s)
            res[f"{name}|{w}"] = s
            eq.rename("equity").to_csv(out / f"equity_{name}_{w}.csv")
            tr.to_csv(out / f"trades_{name}_{w}.csv", index=False)
            fl.to_csv(out / f"fills_{name}_{w}.csv", index=False)
            print(name, w, json.dumps(s, default=str), flush=True)
    (out / f"metrics{'_' + '_'.join(only) if sys.argv[1:] else ''}.json").write_text(
        json.dumps(res, indent=1, default=str)
    )


if __name__ == "__main__":
    main()
