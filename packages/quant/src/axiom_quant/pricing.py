"""Black-76 prices and implied volatility for European options on a forward.

Options wizard U1, KTD3.
"""

import math
from statistics import NormalDist

_N = NormalDist()


def check_inputs(forward: float, strike: float, t: float, rate: float) -> None:
    if not (forward > 0 and strike > 0 and t > 0 and math.isfinite(rate)):
        raise ValueError(
            f"need forward, strike, t > 0 and a finite rate: {forward=} {strike=} {t=} {rate=}"
        )


def d1_d2(forward: float, strike: float, t: float, sigma: float) -> tuple[float, float]:
    sd = sigma * math.sqrt(t)
    d1 = (math.log(forward / strike) + 0.5 * sd * sd) / sd
    return d1, d1 - sd


def black76_price(
    forward: float, strike: float, t: float, rate: float, sigma: float, is_call: bool
) -> float:
    """Discounted Black-76 price; t in years, rate continuously compounded, sigma annualised."""
    check_inputs(forward, strike, t, rate)
    if not sigma > 0:
        raise ValueError(f"sigma must be > 0: {sigma=}")
    d1, d2 = d1_d2(forward, strike, t, sigma)
    df = math.exp(-rate * t)
    if is_call:
        return df * (forward * _N.cdf(d1) - strike * _N.cdf(d2))
    return df * (strike * _N.cdf(-d2) - forward * _N.cdf(-d1))


def implied_vol(
    price: float,
    forward: float,
    strike: float,
    t: float,
    rate: float,
    is_call: bool,
    tol: float = 1e-12,
    max_iter: int = 200,
) -> float:
    """Sigma that reprices `price`. Newton steps, kept inside a shrinking bisection bracket.

    Raises ValueError when the price is outside the no-arbitrage bounds,
    so a bad quote never becomes an IV (R230).
    """
    check_inputs(forward, strike, t, rate)
    df = math.exp(-rate * t)
    intrinsic = df * max(forward - strike, 0.0) if is_call else df * max(strike - forward, 0.0)
    upper_bound = df * forward if is_call else df * strike
    if not (intrinsic < price < upper_bound):
        raise ValueError(f"price {price} outside no-arbitrage bounds ({intrinsic}, {upper_bound})")
    lo, hi = 1e-9, 10.0
    if black76_price(forward, strike, t, rate, hi, is_call) < price:
        raise ValueError(f"price {price} needs sigma above {hi}")
    sigma = 0.3
    for _ in range(max_iter):
        diff = black76_price(forward, strike, t, rate, sigma, is_call) - price
        if abs(diff) < tol * max(1.0, price):
            return sigma
        if diff > 0:
            hi = sigma
        else:
            lo = sigma
        d1, _ = d1_d2(forward, strike, t, sigma)
        vega = df * forward * _N.pdf(d1) * math.sqrt(t)
        step = sigma - diff / vega if vega > 0 else math.nan
        sigma = step if lo < step < hi else 0.5 * (lo + hi)
        if hi - lo < 1e-15:
            return sigma
    raise ValueError(f"implied vol did not converge for {price=}")
