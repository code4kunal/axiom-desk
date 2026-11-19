"""Implied forward per expiry from put-call parity (platform KTD10, options wizard KTD3)."""

import math
from dataclasses import dataclass
from statistics import median


@dataclass(frozen=True, slots=True)
class Quote:
    """Mid prices at one strike; a side is None when it has no usable quote."""

    strike: float
    call_mid: float | None
    put_mid: float | None
    low_quality: bool = False  # R230: stale, untraded or wide; never used in a fit


def implied_forward(quotes: list[Quote], t: float, rate: float, n_strikes: int = 3) -> float:
    """Median of K + e^{rT}(C - P) over the n strikes where |C - P| is smallest (nearest the money).

    Raises ValueError when no strike has a clean call and put pair.
    """
    pairs = [
        (q.strike, q.call_mid, q.put_mid)
        for q in quotes
        if not q.low_quality and q.call_mid is not None and q.put_mid is not None
    ]
    if not pairs:
        raise ValueError("no strike has both a clean call and put mid")
    growth = math.exp(rate * t)
    nearest = sorted(pairs, key=lambda p: abs(p[1] - p[2]))[:n_strikes]
    return median(k + growth * (c - p) for k, c, p in nearest)
