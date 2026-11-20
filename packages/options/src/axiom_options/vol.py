"""Realised volatility and VRP (U8)."""

import math
from itertools import pairwise


def realized_vol(closes: list[float], window: int = 20, periods_per_year: int = 252) -> float:
    """Annualised close-to-close vol of the last `window` log returns (sample stdev)."""
    if window < 2 or len(closes) < window + 1:
        raise ValueError(f"need {window + 1} closes, got {len(closes)}")
    tail = closes[-(window + 1) :]
    rets = [math.log(b / a) for a, b in pairwise(tail)]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var * periods_per_year)


def vrp(atm_iv: float, rv: float) -> float:
    """Implied minus realised, in vol points (0.01 = 1 point)."""
    return atm_iv - rv
