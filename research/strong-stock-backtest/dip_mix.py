"""Cap-mix grid for the dip module, gated at win rate > 80% and CAGR > 20%.

Pre-registered 2026-11-16, before any run of this grid:
  trigger T2 (RSI(2) < 10) only; T1 failed in both periods.
  pick    A_flag | A_or_B
  exit    sma5 | prev_high (next open after a close above the prior bar's high)
  sizing  10x10 (10 slots at 10%) | mix (10x10 with at most 4 large, 3 mid, 3 small)
          | 5x20 (5 slots at 20%)
Size buckets: daily rank by 20-day median traded value; top 100 large, 101-250 mid, rest small.
Gate is checked on 2016-2023 only. The 2024-2026 holdout runs only for dev passers.

Run: python dip_mix.py
"""

import json

import pandas as pd
import run
from dip import DEV, HOLD, portfolio, signals, stats

GATE = {"win_rate_pct": 80.0, "cagr_pct": 20.0}
SIZING = {
    "10x10": {"max_pos": 10, "weight": 0.10},
    "mix": {"max_pos": 10, "weight": 0.10, "quota": {"L": 4, "M": 3, "S": 3}},
    "5x20": {"max_pos": 5, "weight": 0.20},
}
PICKS = {"A_flag": lambda s: s[s.flag], "A_or_B": lambda s: s}


def passes(m):
    return all((m[k] or 0) > v for k, v in GATE.items())


def main():
    P = run.prepare("india")
    out = run.OUT / "dip_mix"
    out.mkdir(parents=True, exist_ok=True)
    res, buckets = {}, []
    for rule in ("sma5", "prev_high"):
        sig = signals(P, rule=rule)
        sig = sig[sig.trigger == "T2"]
        for pick, f in PICKS.items():
            g = f(sig)
            for size, kw in SIZING.items():
                key = f"{rule}|{pick}|{size}"
                eq, tr = portfolio(P, g, pd.Timestamp(DEV[0]), pd.Timestamp(DEV[1]), **kw)
                res[key] = {"dev": stats(eq, tr, P["bench"])}
                res[key]["dev_pass"] = passes(res[key]["dev"])
                if res[key]["dev_pass"]:
                    eq, tr = portfolio(P, g, pd.Timestamp(HOLD[0]), pd.Timestamp(HOLD[1]), **kw)
                    res[key]["holdout"] = stats(eq, tr, P["bench"])
            dev = g[(g.entry_date >= DEV[0]) & (g.entry_date <= DEV[1])]
            r = 100 * (dev.exit / dev.entry - 1) - 100 * run.MARKETS["india"]["slip"] * 2
            for b, x in r.groupby(dev.bucket):
                buckets.append({"rule": rule, "pick": pick, "bucket": b, "n": len(x),
                                "win_pct": round(100 * (x > 0).mean(), 1),
                                "mean_pct": round(x.mean(), 2)})  # fmt: skip
    (out / "metrics.json").write_text(json.dumps(res, indent=1, default=str))
    pd.DataFrame(buckets).to_csv(out / "buckets_dev.csv", index=False)
    print(pd.DataFrame(buckets).to_string(index=False))
    for k, v in res.items():
        d = v["dev"]
        cols = ("trades", "win_rate_pct", "profit_factor", "cagr_pct", "max_dd_pct", "calmar",
                "sharpe", "exposure_pct")  # fmt: skip
        print(k, "PASS" if v["dev_pass"] else "fail", {x: d[x] for x in cols})


if __name__ == "__main__":
    main()
