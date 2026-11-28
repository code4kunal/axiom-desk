"""Build swing-synthetic.json: a SYNTHETIC scan snapshot to run axiom-swing without credentials.

Every number is invented (seeded): SSVI smiles priced with Black-76, a made-up OI profile and GBM
closes scaled to a target realised vol. It exercises the code path, it is not market data.

    uv run python services/monitor/snapshots/make_synthetic.py
"""

import json
import math
import random
from datetime import date, datetime
from pathlib import Path
from typing import Any

from axiom_quant.greeks import black76_greeks
from axiom_quant.pricing import black76_price
from axiom_quant.surface import ssvi_w

AS_OF = datetime.fromisoformat("2026-11-27T15:25:00+05:30")
WEEKLY = ["2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-26"]
MONTHLY = ["2026-12-29", "2027-01-26", "2027-02-23"]
RATE = 0.065

# name: spot, strike step, ATM IV, skew rho, target RV, daily drift, expiries, IV history range
BOOK = {
    "NIFTY": (24350.0, 50.0, 0.135, -0.55, 0.095, 0.0004, WEEKLY, None),
    "BANKNIFTY": (52800.0, 100.0, 0.150, -0.45, 0.170, -0.0008, MONTHLY, (0.11, 0.24)),
    "RELIANCE": (1540.0, 10.0, 0.210, -0.30, 0.300, 0.0025, MONTHLY, (0.19, 0.36)),
    "HDFCBANK": (1985.0, 10.0, 0.190, -0.35, 0.140, 0.0001, MONTHLY, (0.13, 0.27)),
    "ICICIBANK": (1410.0, 10.0, 0.200, -0.35, 0.215, -0.0002, MONTHLY, (0.15, 0.30)),
    "INFY": (1880.0, 20.0, 0.240, -0.25, 0.180, -0.0018, MONTHLY, (0.17, 0.33)),
    "SBIN": (905.0, 5.0, 0.230, -0.30, 0.330, -0.0030, MONTHLY, (0.18, 0.34)),
}


def tick(x: float) -> float:
    return max(0.05, round(x / 0.05) * 0.05)


def closes(rng: random.Random, spot: float, rv: float, drift: float, n: int = 300) -> list[float]:
    z = [rng.gauss(0, 1) for _ in range(n)]
    m = sum(z) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in z) / (n - 1))
    rets = [drift + (x - m) / sd * rv / math.sqrt(252) for x in z]
    out = [spot]
    for r in reversed(rets):  # walk back from today's spot
        out.append(out[-1] / math.exp(r))
    return [round(c, 2) for c in reversed(out)]


def chain(
    rng: random.Random, spot: float, step: float, iv: float, rho: float, exp: date
) -> dict[str, Any]:
    t = (
        (datetime.combine(exp, datetime.min.time()) - AS_OF.replace(tzinfo=None)).total_seconds()
        + 15.5 * 3600
    ) / (365 * 24 * 3600)
    f = spot * math.exp(RATE * t)
    theta = iv * iv * t
    phi = 0.8 / math.sqrt(theta)
    centre = round(spot / step) * step
    oc: dict[str, dict[str, Any]] = {}
    sid = rng.randint(30000, 90000)
    for i in range(-40, 41):
        k = centre + i * step
        vol = math.sqrt(ssvi_w(math.log(k / f), theta, rho, phi) / t)
        row: dict[str, Any] = {}
        for side, call in (("ce", True), ("pe", False)):
            px = black76_price(f, k, t, RATE, vol, call)
            if px < 0.5:
                continue
            half = max(0.05, 0.004 * px)
            wall = centre + step * 8 if call else centre - step * 8  # resistance / support
            oi = 4e6 * math.exp(-(((k - wall) / (step * 5)) ** 2)) * rng.uniform(0.6, 1.4) + 1e4
            sid += 1
            row[side] = {
                "security_id": sid,
                "top_bid_price": tick(px - half),
                "top_ask_price": tick(px + half),
                "last_price": tick(px),
                "previous_close_price": tick(px * rng.uniform(0.9, 1.1)),
                "oi": round(oi),
                "previous_oi": round(oi * rng.uniform(0.75, 1.1)),
                "volume": rng.randint(500, 200000),
                "implied_volatility": round(100 * vol, 2),
                "greeks": {"delta": round(black76_greeks(f, k, t, RATE, vol, call).delta, 4)},
            }
        if row:
            oc[f"{k:.6f}"] = row
    return {"data": {"last_price": spot, "oc": oc}}


def main() -> None:
    rng = random.Random(20261127)
    today = AS_OF.date()
    out: dict[str, Any] = {
        "synthetic": True,
        "as_of": AS_OF.isoformat(),
        "underlyings": {},
        "closes": {},
        "iv_history": {},
    }
    for name, (spot, step, iv, rho, rv, drift, exps, ivh) in BOOK.items():
        chains: dict[str, Any] = {}
        for e in exps:
            d = date.fromisoformat(e)
            if 14 <= (d - today).days <= 60 and len(chains) < 2:
                # back months carry a touch more vol: an upward term structure
                chains[e] = chain(rng, spot, step, iv + 0.006 * len(chains), rho, d)
        out["underlyings"][name] = {"expiries": exps, "chains": chains}
        out["closes"][name] = closes(rng, spot, rv, drift)
        if ivh:
            lo, hi = ivh
            out["iv_history"][name] = [round(rng.uniform(lo, hi), 4) for _ in range(252)]
    vix = [
        round(10.5 + 8.5 * (0.5 + 0.5 * math.sin(i / 23)) * rng.uniform(0.9, 1.1), 2)
        for i in range(299)
    ]
    out["closes"]["INDIA VIX"] = [*vix, 14.6]
    path = Path(__file__).with_name("swing-synthetic.json")
    path.write_text(json.dumps(out, separators=(",", ":")))
    print(f"wrote {path} ({path.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
