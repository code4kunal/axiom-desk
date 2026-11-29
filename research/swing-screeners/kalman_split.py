"""Information only (README 18-21): parents' saved trades split by Kalman state at the signal.

Ex post, so it describes; it cannot pick a rule. Usage: python kalman_split.py SB4CE SBEPCE
"""

import os
import sys

import pandas as pd
import swing


def main(books):
    os.chdir(swing.SSB)
    P = swing.run.prepare("nse_all")
    b = P["bench"].dropna()
    kn = pd.Series(swing.kal_up(b.to_numpy()), b.index)
    ks = {
        tk: pd.Series(swing.kal_up(P["c"][tk].dropna().to_numpy()), P["c"][tk].dropna().index)
        for tk in P["tick"]
    }
    for book in books:
        for w in ("dev", "spent_2024_26"):
            tr = pd.read_csv(
                swing.HERE / "results" / f"trades_{book}_{w}.csv", parse_dates=["signal_date"]
            )
            tr["KN"] = tr.signal_date.map(kn).fillna(False).astype(bool)
            tr["KS"] = [
                bool(ks[t].get(d, False)) for t, d in zip(tr.ticker, tr.signal_date, strict=True)
            ]
            for key in ("KN", "KS"):
                g = tr.groupby(key).ret_pct.agg(
                    n="size", mean="mean", win=lambda r: (r > 0).mean() * 100
                )
                g["pnl_share_%"] = tr.groupby(key).pnl.sum() / tr.pnl.sum() * 100
                print(f"{book} {w} by {key}\n{g.round(2)}\n", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or ["SB4CE", "SBEPCE"])
