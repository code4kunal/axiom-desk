import json
import math
from pathlib import Path
from typing import Any

import pytest
from axiom_quant.greeks import black76_greeks
from axiom_quant.pricing import black76_price, implied_vol

GOLDEN = (
    Path(__file__).parents[3] / "specs" / "quant" / "golden" / "pricing" / "black76_published.json"
)
CASES: list[dict[str, Any]] = json.loads(GOLDEN.read_text())["cases"]

# Nifty-like grid: deep ITM to far OTM, 1 day to 1 year, low to stressed vol.
GRID = [
    (forward, strike, t, sigma, is_call)
    for forward in (24000.0,)
    for strike in (19000.0, 22800.0, 24000.0, 25200.0, 30000.0)
    for t in (1 / 365, 7 / 365, 30 / 365, 1.0)
    for sigma in (0.08, 0.15, 0.45)
    for is_call in (True, False)
]
RATE = 0.065


@pytest.mark.golden
@pytest.mark.parametrize("case", CASES, ids=[c["source"][:40] for c in CASES])
def test_published_examples(case: dict[str, Any]) -> None:
    got = black76_price(
        case["forward"], case["strike"], case["t"], case["rate"], case["sigma"], case["is_call"]
    )
    assert abs(got - case["price"]) <= case["tol"]


@pytest.mark.parametrize(("forward", "strike", "t", "sigma"), {g[:4] for g in GRID})
def test_put_call_parity(forward: float, strike: float, t: float, sigma: float) -> None:
    call = black76_price(forward, strike, t, RATE, sigma, True)
    put = black76_price(forward, strike, t, RATE, sigma, False)
    assert call - put == pytest.approx(math.exp(-RATE * t) * (forward - strike), abs=1e-9 * forward)


def _time_value(forward: float, strike: float, t: float, sigma: float, is_call: bool) -> float:
    intrinsic = math.exp(-RATE * t) * max(
        (forward - strike) if is_call else (strike - forward), 0.0
    )
    return black76_price(forward, strike, t, RATE, sigma, is_call) - intrinsic


# IV is only defined to double precision where the option still has time value.
INVERTIBLE = [g for g in GRID if _time_value(*g) >= 1e-6 * g[0]]


def test_invertible_grid_is_not_trivial() -> None:
    assert len(INVERTIBLE) >= 60


@pytest.mark.parametrize(("forward", "strike", "t", "sigma", "is_call"), INVERTIBLE)
def test_iv_round_trip(
    forward: float, strike: float, t: float, sigma: float, is_call: bool
) -> None:
    price = black76_price(forward, strike, t, RATE, sigma, is_call)
    assert implied_vol(price, forward, strike, t, RATE, is_call) == pytest.approx(sigma, rel=1e-7)


@pytest.mark.parametrize(("forward", "strike", "t", "sigma", "is_call"), GRID)
def test_greeks_match_finite_differences(
    forward: float, strike: float, t: float, sigma: float, is_call: bool
) -> None:
    g = black76_greeks(forward, strike, t, RATE, sigma, is_call)

    def p(f: float = forward, tt: float = t, s: float = sigma) -> float:
        return black76_price(f, strike, tt, RATE, s, is_call)

    h_f, h_s, h_t = forward * 1e-4, 1e-5, min(t * 1e-3, 1e-5)
    scale = forward
    assert g.price == p()
    assert g.delta == pytest.approx((p(f=forward + h_f) - p(f=forward - h_f)) / (2 * h_f), abs=1e-6)
    assert g.gamma == pytest.approx(
        (p(f=forward + h_f) - 2 * p() + p(f=forward - h_f)) / h_f**2, abs=1e-6 / h_f
    )
    assert g.vega == pytest.approx(
        (p(s=sigma + h_s) - p(s=sigma - h_s)) / (2 * h_s), abs=1e-5 * scale
    )
    # theta is the change as calendar time passes, i.e. as t shrinks
    assert g.theta == pytest.approx(-(p(tt=t + h_t) - p(tt=t - h_t)) / (2 * h_t), abs=1e-4 * scale)


@pytest.mark.parametrize(
    "args",
    [
        (0.0, 100.0, 1.0, 0.05, 0.2),
        (100.0, -1.0, 1.0, 0.05, 0.2),
        (100.0, 100.0, 0.0, 0.05, 0.2),
        (100.0, 100.0, 1.0, math.nan, 0.2),
        (100.0, 100.0, 1.0, 0.05, 0.0),
    ],
)
def test_bad_inputs_raise(args: tuple[float, float, float, float, float]) -> None:
    with pytest.raises(ValueError):
        black76_price(*args, True)


@pytest.mark.parametrize(
    ("price", "is_call"),
    [(0.5, True), (100.0, True), (0.0, False), (200.0, False)],
)
def test_iv_refuses_prices_outside_arbitrage_bounds(price: float, is_call: bool) -> None:
    # forward 101, strike 100, 1y: call intrinsic ~0.95, put upper bound ~95
    with pytest.raises(ValueError):
        implied_vol(price, 101.0, 100.0, 1.0, 0.05, is_call)
