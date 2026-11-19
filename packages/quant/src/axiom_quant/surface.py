"""SSVI slice per expiry with butterfly and calendar checks.

Platform U9/KTD10, options wizard U2/KTD4.

Slice: w(k) = theta/2 * (1 + rho*phi*k + sqrt((phi*k + rho)^2 + 1 - rho^2)), k = ln(K/F),
w = total implied variance sigma^2 * t. theta is seeded from the market ATM total variance and
fitted with (rho, phi); phi is kept inside the Gatheral-Jacquier (2014, Thm 4.2)
no-butterfly bounds:
theta*phi*(1+|rho|) < 4 and theta*phi^2*(1+|rho|) <= 4.
A failed fit or check returns Unavailable, never raw per-strike IV (R68).
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

from axiom_quant.forward import Quote, implied_forward
from axiom_quant.greeks import Greeks, black76_greeks
from axiom_quant.pricing import black76_price, implied_vol

MIN_POINTS = 5
MAX_RMSE_VOL = 0.01  # fit rejected when RMS error in implied vol exceeds 1 vol point
_RHO_MAX = 0.999


@dataclass(frozen=True, slots=True)
class Unavailable:
    reason: str


@dataclass(frozen=True, slots=True)
class Slice:
    forward: float
    t: float
    rate: float
    theta: float
    rho: float
    phi: float
    rmse_vol: float
    dropped: tuple[float, ...]  # strikes filtered out before the fit

    def total_variance(self, k: float) -> float:
        return ssvi_w(k, self.theta, self.rho, self.phi)

    def iv(self, strike: float) -> float:
        return math.sqrt(self.total_variance(math.log(strike / self.forward)) / self.t)

    def price(self, strike: float, is_call: bool) -> float:
        return black76_price(self.forward, strike, self.t, self.rate, self.iv(strike), is_call)

    def greeks(self, strike: float, is_call: bool) -> Greeks:
        return black76_greeks(self.forward, strike, self.t, self.rate, self.iv(strike), is_call)


def ssvi_w(k: float, theta: float, rho: float, phi: float) -> float:
    z = phi * k + rho
    return 0.5 * theta * (1 + rho * phi * k + math.sqrt(z * z + 1 - rho * rho))


def butterfly_density(k: float, theta: float, rho: float, phi: float) -> float:
    """Gatheral's g(k); a slice is free of butterfly arbitrage where g >= 0."""
    z = phi * k + rho
    r = math.sqrt(z * z + 1 - rho * rho)
    w = 0.5 * theta * (1 + rho * phi * k + r)
    w1 = 0.5 * theta * (rho * phi + phi * z / r)
    w2 = 0.5 * theta * phi * phi * (1 - rho * rho) / r**3
    return (1 - k * w1 / (2 * w)) ** 2 - w1 * w1 / 4 * (1 / w + 0.25) + w2 / 2


def phi_max(theta: float, rho: float) -> float:
    a = 1 + abs(rho)
    return min(4 / (theta * a), math.sqrt(4 / (theta * a)))


def _nelder_mead(
    f: Callable[[list[float]], float], x0: list[float], step: float, iters: int = 400
) -> list[float]:
    n = len(x0)
    pts = [x0] + [[x + (step if i == j else 0.0) for j, x in enumerate(x0)] for i in range(n)]
    vals = [f(p) for p in pts]
    for _ in range(iters):
        order = sorted(range(n + 1), key=lambda i: vals[i])
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        if vals[-1] - vals[0] <= 1e-30:
            break
        c = [sum(p[j] for p in pts[:-1]) / n for j in range(n)]
        refl = [c[j] + (c[j] - pts[-1][j]) for j in range(n)]
        fr = f(refl)
        if fr < vals[0]:
            exp = [c[j] + 2 * (c[j] - pts[-1][j]) for j in range(n)]
            fe = f(exp)
            pts[-1], vals[-1] = (exp, fe) if fe < fr else (refl, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = refl, fr
        else:
            con = [c[j] + 0.5 * (pts[-1][j] - c[j]) for j in range(n)]
            fc = f(con)
            if fc < vals[-1]:
                pts[-1], vals[-1] = con, fc
            else:
                pts = [pts[0]] + [
                    [pts[0][j] + 0.5 * (p[j] - pts[0][j]) for j in range(n)] for p in pts[1:]
                ]
                vals = [vals[0]] + [f(p) for p in pts[1:]]
    return pts[min(range(n + 1), key=lambda i: vals[i])]


def _drop_convexity_violations(
    points: list[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[float]]:
    """Remove call prices (strike, price) that break monotone-decreasing convexity, worst first."""
    pts = sorted(points)
    dropped: list[float] = []
    while len(pts) >= 3:
        worst, excess = -1, 0.0
        for i in range(1, len(pts) - 1):
            (k0, c0), (k1, c1), (k2, c2) = pts[i - 1], pts[i], pts[i + 1]
            chord = c0 + (c2 - c0) * (k1 - k0) / (k2 - k0)
            e = max(c1 - chord, c1 - c0, c2 - c1)  # above the chord, or not decreasing
            if e > excess + 1e-12:
                worst, excess = i, e
        if worst < 0:
            break
        dropped.append(pts.pop(worst)[0])
    return pts, dropped


def fit_slice(quotes: list[Quote], t: float, rate: float) -> Slice | Unavailable:
    try:
        forward = implied_forward(quotes, t, rate)
    except ValueError as e:
        return Unavailable(f"no forward: {e}")
    df = math.exp(-rate * t)
    # OTM side per strike, expressed as a call price through parity for the convexity filter.
    calls: list[tuple[float, float]] = []
    for q in quotes:
        if q.low_quality:
            continue
        if q.strike >= forward and q.call_mid is not None:
            calls.append((q.strike, q.call_mid))
        elif q.strike < forward and q.put_mid is not None:
            calls.append((q.strike, q.put_mid + df * (forward - q.strike)))
    calls, dropped = _drop_convexity_violations(calls)
    market: list[tuple[float, float]] = []  # (k, total variance)
    for strike, call in calls:
        is_call = strike >= forward
        price = call if is_call else call - df * (forward - strike)
        try:
            vol = implied_vol(price, forward, strike, t, rate, is_call)
        except ValueError:
            dropped.append(strike)
            continue
        market.append((math.log(strike / forward), vol * vol * t))
    if len(market) < MIN_POINTS:
        return Unavailable(f"only {len(market)} usable strikes, need {MIN_POINTS}")
    below = [p for p in market if p[0] <= 0]
    above = [p for p in market if p[0] >= 0]
    if not below or not above:
        return Unavailable("strikes do not straddle the forward")
    (k0, w0), (k1, w1) = max(below), min(above)
    theta0 = w0 if k1 == k0 else w0 + (w1 - w0) * (0 - k0) / (k1 - k0)

    def params(x: list[float]) -> tuple[float, float, float]:
        theta = theta0 * math.exp(x[2])
        rho = _RHO_MAX * math.tanh(x[0])
        return (
            theta,
            rho,
            phi_max(theta, rho) / (1 + math.exp(-x[1])),
        )  # phi strictly inside its bound

    def loss(x: list[float]) -> float:
        theta, rho, phi = params(x)
        return sum((ssvi_w(k, theta, rho, phi) - w) ** 2 for k, w in market)

    x = _nelder_mead(loss, [0.0, 0.0, 0.0], 0.5)
    for _ in range(3):  # restart small to polish; Nelder-Mead stalls on long valleys
        x = _nelder_mead(loss, x, 0.01, iters=2000)
    theta, rho, phi = params(x)
    rmse = math.sqrt(
        sum((math.sqrt(ssvi_w(k, theta, rho, phi) / t) - math.sqrt(w / t)) ** 2 for k, w in market)
        / len(market)
    )
    if rmse > MAX_RMSE_VOL:
        return Unavailable(f"fit error {rmse:.4f} vol exceeds {MAX_RMSE_VOL}")
    grid = [i / 50 for i in range(-150, 151)]
    if min(butterfly_density(k, theta, rho, phi) for k in grid) < 0:
        return Unavailable("butterfly check failed")
    return Slice(forward, t, rate, theta, rho, phi, rmse, tuple(sorted(dropped)))


def check_calendar(slices: list[Slice | Unavailable]) -> list[Slice | Unavailable]:
    """Check slices sorted by t for calendar arbitrage.

    A slice whose total variance falls below an earlier slice's anywhere on the grid is replaced
    by Unavailable.
    """
    ts = [s.t for s in slices if isinstance(s, Slice)]
    if ts != sorted(ts):
        raise ValueError("slices must be sorted by expiry")
    grid = [i / 50 for i in range(-150, 151)]
    out: list[Slice | Unavailable] = []
    prev: Slice | None = None
    for s in slices:
        if (
            isinstance(s, Slice)
            and prev is not None
            and any(s.total_variance(k) < prev.total_variance(k) - 1e-12 for k in grid)
        ):
            out.append(Unavailable(f"calendar check failed against t={prev.t:.6f}"))
            continue
        if isinstance(s, Slice):
            prev = s
        out.append(s)
    return out
