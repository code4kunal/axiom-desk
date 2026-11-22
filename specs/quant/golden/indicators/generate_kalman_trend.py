# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = []
# ///
"""Regenerate kalman_trend.json from bars.csv.

Run from the repo root: uv run --no-project specs/quant/golden/indicators/generate_kalman_trend.py

TA-Lib has no Kalman filter, so the reference is the plain scalar recursion written out here,
independent of the package code. See specs/quant/kalman_trend.md.
"""

import csv
import json
from pathlib import Path

HERE = Path(__file__).parent
FAST, SLOW = 50, 150


def line(closes: list[float], length: int) -> list[float | None]:
    r, q, p = 0.01 * length, 0.1 / length, 1.0
    est = closes[0]
    out: list[float | None] = []
    for i, c in enumerate(closes):
        k = p / (p + r)
        if i:
            est += k * (c - est)
        out.append(est if i else None)
        p = (1 - k) * p + q
    return out


def main() -> None:
    with (HERE / "bars.csv").open() as f:
        closes = [float(r["close"]) for r in csv.DictReader(f)]
    fast, slow = line(closes, FAST), line(closes, SLOW)
    n = len(closes)
    f_out = [fast[i] if i >= 2 * FAST else None for i in range(n)]
    s_out = [slow[i] if i >= 2 * SLOW else None for i in range(n)]
    up: list[float | None] = []
    for a, b in zip(f_out, s_out, strict=True):
        up.append(None if a is None or b is None else float(a > b))
    record = {
        "indicator": "kalman_trend",
        "version": 1,
        "params": {"fast": FAST, "slow": SLOW},
        "bars": "bars.csv",
        "source": "scalar Kalman recursion in generate_kalman_trend.py",
        "how": "R=0.01*L, Q=0.1/L, P0=1; each line shown from 2*L bars; trend_up = fast > slow",
        "tolerance": {"rel": 1e-9, "abs": 1e-9},
        "outputs": {"fast": f_out, "slow": s_out, "trend_up": up},
    }
    (HERE / "kalman_trend.json").write_text(json.dumps(record, indent=1) + "\n")


if __name__ == "__main__":
    main()
