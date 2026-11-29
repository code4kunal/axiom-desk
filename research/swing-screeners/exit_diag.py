"""Information only: are the books booking early? Every signal in dev, before the slot limit.

Per trade: gross return, peak close before exit (MFE), and the close 5/20/60 sessions after the
exit. Usage: python exit_diag.py SB4CE SBEPCEKN
"""

import os
import sys

import numpy as np
import pandas as pd
import swing

COST = 0.45  # % round trip, about what the engine charges (README)


def rows(P, book, a0, a1):
    out = []
    for tk in P["tick"]:
        a = swing.arrays(P, tk)
        if len(a["c"]) < 300:
            continue
        c, d = a["c"], a["dates"]
        for p in swing.book_trades(a, book):
            if not (a0 <= d[p["e"]] <= a1):
                continue
            legs = p["legs"]
            px = sum(f * x for _, x, f, _ in legs) / sum(f for _, _, f, _ in legs)
            x = legs[-1][0]
            fwd = {k: c[min(x + k, len(c) - 1)] / px * 100 - 100 for k in (5, 20, 60)}
            out.append(
                dict(
                    reason=legs[-1][3],
                    ret=px / p["entry"] * 100 - 100 - COST,
                    mfe=c[p["e"] : x + 1].max() / p["entry"] * 100 - 100,
                    bars=x - p["e"] + 1,
                    rs=p["rs"],
                    **{f"after{k}": v for k, v in fwd.items()},
                )
            )
    return pd.DataFrame(out)


def main(books):
    os.chdir(swing.SSB)
    P = swing.run.prepare("nse_all")
    a0, a1 = (pd.Timestamp(x) for x in swing.WINDOWS["dev"])
    for book in books:
        t = rows(P, book, a0, a1)
        top = t[t.rs >= t.rs.quantile(0.9)]
        print(f"== {book} dev, all {len(t)} signals (no slot limit), net of {COST}% costs")
        print(
            f"mean {t.ret.mean():.2f}%  win {(t.ret > 0).mean() * 100:.1f}%  median bars "
            f"{t.bars.median():.0f}  top-10% RS mean {top.ret.mean():.2f}% (n={len(top)})"
        )
        g = t.groupby("reason").agg(
            n=("ret", "size"),
            mean_ret=("ret", "mean"),
            mean_mfe=("mfe", "mean"),
            bars=("bars", "median"),
            after5=("after5", "mean"),
            after20=("after20", "mean"),
            after60=("after60", "mean"),
        )
        print(g.round(2))
        w = t[t.ret > 0]
        print(
            f"winners: avg ret {w.ret.mean():.2f}% vs avg peak {w.mfe.mean():.2f}% "
            f"(kept {w.ret.mean() / w.mfe.mean() * 100:.0f}%)"
        )
        big = t[t.mfe >= 20]
        print(
            f"trades that reached +20% at a close: {len(big)} ({len(big) / len(t) * 100:.1f}%), "
            f"avg exit {big.ret.mean():.2f}%, avg peak {big.mfe.mean():.2f}%"
        )
        print(
            f"share of trades by bars held: {np.histogram(t.bars, [0, 3, 6, 11, 21, 61, 9999])[0]}"
        )
        print(flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or ["SB4CE", "SBEPCEKN"])
