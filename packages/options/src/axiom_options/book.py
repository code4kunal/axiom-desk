"""Position risk in trader units (U8, R244, R235).

Per leg: delta in underlying units, gamma per 1 point, vega in rupees per vol point,
theta in rupees per calendar day. A future is delta = qty and nothing else.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LegRisk:
    label: str
    qty: int
    delta: float
    gamma: float
    vega: float
    theta: float
    source: str  # "surface", "future", or "broker" when the surface was unavailable


@dataclass(frozen=True, slots=True)
class BookRisk:
    delta: float
    gamma: float
    vega: float
    theta: float
    blind_legs: tuple[str, ...]  # legs without surface greeks (guard blind)


def option_leg(
    label: str, qty: int, delta: float, gamma: float, vega_per_1: float, theta_per_year: float
) -> LegRisk:
    """Scale per-unit Black-76 greeks (vega per 1.00 sigma, theta per year) by signed quantity."""
    return LegRisk(
        label,
        qty,
        qty * delta,
        qty * gamma,
        qty * vega_per_1 / 100,
        qty * theta_per_year / 365,
        "surface",
    )


def future_leg(label: str, qty: int) -> LegRisk:
    return LegRisk(label, qty, float(qty), 0.0, 0.0, 0.0, "future")


def aggregate(legs: list[LegRisk]) -> BookRisk:
    return BookRisk(
        delta=sum(leg.delta for leg in legs),
        gamma=sum(leg.gamma for leg in legs),
        vega=sum(leg.vega for leg in legs),
        theta=sum(leg.theta for leg in legs),
        blind_legs=tuple(leg.label for leg in legs if leg.source == "broker"),
    )
