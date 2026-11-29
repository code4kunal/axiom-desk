"""Black-76 greeks (options wizard U1).

Theta is per year of calendar time; divide by 365 for per day.
"""

import math
from dataclasses import dataclass
from statistics import NormalDist

from axiom_quant.pricing import black76_price, check_inputs, d1_d2

_N = NormalDist()


@dataclass(frozen=True, slots=True)
class Greeks:
    price: float
    delta: float  # per unit move of the forward
    gamma: float
    vega: float  # per 1.00 of sigma; divide by 100 for per vol point
    theta: float


def black76_greeks(
    forward: float, strike: float, t: float, rate: float, sigma: float, is_call: bool
) -> Greeks:
    price = black76_price(forward, strike, t, rate, sigma, is_call)
    check_inputs(forward, strike, t, rate)
    d1, _ = d1_d2(forward, strike, t, sigma)
    df = math.exp(-rate * t)
    sqrt_t = math.sqrt(t)
    pdf = _N.pdf(d1)
    delta = df * _N.cdf(d1) if is_call else -df * _N.cdf(-d1)
    gamma = df * pdf / (forward * sigma * sqrt_t)
    vega = df * forward * pdf * sqrt_t
    theta = rate * price - df * forward * pdf * sigma / (2 * sqrt_t)
    return Greeks(price, delta, gamma, vega, theta)
