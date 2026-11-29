import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from axiom_quant.forward import Quote, implied_forward
from axiom_quant.greeks import black76_greeks
from axiom_quant.pricing import black76_price
from axiom_quant.surface import (
    Slice,
    Unavailable,
    butterfly_density,
    check_calendar,
    fit_slice,
    phi_max,
    ssvi_w,
)

GOLDEN = Path(__file__).parents[3] / "specs" / "quant" / "golden" / "surface" / "ssvi_chains.json"
CASES: list[dict[str, Any]] = json.loads(GOLDEN.read_text())["cases"]


def quotes_of(case: dict[str, Any]) -> list[Quote]:
    return [Quote(q["strike"], q["call_mid"], q["put_mid"]) for q in case["quotes"]]


def fitted(case: dict[str, Any], quotes: list[Quote] | None = None) -> Slice:
    s = fit_slice(quotes if quotes is not None else quotes_of(case), case["t"], case["rate"])
    assert isinstance(s, Slice), s
    return s


@pytest.mark.golden
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fit_recovers_generating_parameters(case: dict[str, Any]) -> None:
    s = fitted(case)
    assert s.forward == pytest.approx(case["forward"], rel=1e-9)
    assert s.theta == pytest.approx(case["theta"], rel=1e-6)
    assert s.rho == pytest.approx(case["rho"], abs=1e-4)
    assert s.phi == pytest.approx(case["phi"], rel=1e-4)
    assert s.rmse_vol < 1e-5
    assert s.dropped == ()


@pytest.mark.golden
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_slice_reprices_the_chain(case: dict[str, Any]) -> None:
    s = fitted(case)
    for q in case["quotes"]:
        assert s.price(q["strike"], True) == pytest.approx(
            q["call_mid"], abs=1e-4 * case["forward"] * 1e-2
        )


def test_forward_from_parity_with_noise_uses_median_near_the_money() -> None:
    case = CASES[1]
    quotes = quotes_of(case)
    noisy = [
        replace(q, call_mid=q.call_mid + 0.5) if i % 7 == 0 and q.call_mid is not None else q
        for i, q in enumerate(quotes)
    ]
    growth = math.exp(case["rate"] * case["t"])
    assert implied_forward(noisy, case["t"], case["rate"]) == pytest.approx(
        case["forward"], abs=0.5 * growth
    )


def test_forward_needs_a_clean_pair() -> None:
    with pytest.raises(ValueError):
        implied_forward([Quote(100.0, 5.0, None), Quote(105.0, None, 4.0)], 0.1, 0.05)


def test_butterfly_arbitrage_quote_is_filtered_and_fit_passes() -> None:
    case = CASES[1]
    quotes = quotes_of(case)
    i = next(i for i, q in enumerate(quotes) if q.strike > case["forward"] * 1.03)
    bad, mid = quotes[i].strike, quotes[i].call_mid
    assert mid is not None
    quotes[i] = replace(quotes[i], call_mid=mid * 1.6)  # spikes above the chord: negative butterfly
    s = fitted(case, quotes)
    assert s.dropped == (bad,)
    assert s.theta == pytest.approx(case["theta"], rel=1e-6)


def test_low_quality_quotes_never_enter_the_fit() -> None:
    case = CASES[2]
    quotes = [
        replace(q, low_quality=True, call_mid=None if q.call_mid is None else q.call_mid * 3)
        if i % 3 == 0
        else q
        for i, q in enumerate(quotes_of(case))
    ]
    s = fitted(case, quotes)
    assert s.rho == pytest.approx(case["rho"], abs=1e-4)


def test_thin_chain_is_unavailable_and_gives_no_iv() -> None:
    case = CASES[0]
    quotes = quotes_of(case)
    atm = min(range(len(quotes)), key=lambda i: abs(quotes[i].strike - case["forward"]))
    s = fit_slice(quotes[atm - 2 : atm + 2], case["t"], case["rate"])
    assert isinstance(s, Unavailable)
    assert not hasattr(s, "iv")


def test_unfittable_smile_is_unavailable() -> None:
    # vol quadratic in log-moneyness: total variance grows like k^4, SSVI wings only like |k|
    f, t, r = 24000.0, 27 / 365, 0.065
    quotes: list[Quote] = []
    for i in range(-48, 49):
        k = f + 50.0 * i
        vol = 0.14 + 30 * math.log(k / f) ** 2
        quotes.append(
            Quote(k, black76_price(f, k, t, r, vol, True), black76_price(f, k, t, r, vol, False))
        )
    s = fit_slice(quotes, t, r)
    assert isinstance(s, Unavailable) and s.reason.startswith("fit error"), s


def test_fitted_slices_pass_numeric_butterfly_check() -> None:
    for case in CASES:
        s = fitted(case)
        assert min(butterfly_density(k / 50, s.theta, s.rho, s.phi) for k in range(-150, 151)) >= 0


def test_butterfly_check_has_bite_beyond_the_bound() -> None:
    theta, rho = 0.01, -0.5
    phi = 3 * phi_max(theta, rho)
    assert min(butterfly_density(k / 50, theta, rho, phi) for k in range(-150, 151)) < 0


def test_calendar_violation_marks_the_later_slice_unavailable() -> None:
    weekly, monthly = fitted(CASES[0]), fitted(CASES[1])
    assert check_calendar([weekly, monthly]) == [weekly, monthly]
    shrunk = replace(monthly, theta=weekly.theta * 0.5)
    out = check_calendar([weekly, shrunk])
    assert out[0] == weekly and isinstance(out[1], Unavailable)
    with pytest.raises(ValueError):
        check_calendar([monthly, weekly])


def test_greeks_come_from_the_surface_vol() -> None:
    s = fitted(CASES[1])
    strike = 24500.0
    g = s.greeks(strike, False)
    assert g == black76_greeks(s.forward, strike, s.t, s.rate, s.iv(strike), False)


def test_forward_ignores_low_quality_pairs() -> None:
    case = CASES[1]
    quotes = quotes_of(case)
    # two stale C == P pairs far from the money win the |C - P| ranking and outvote the median
    for i in (0, 1):
        quotes[i] = replace(quotes[i], put_mid=quotes[i].call_mid, low_quality=True)
    assert implied_forward(quotes, case["t"], case["rate"]) == pytest.approx(
        case["forward"], rel=1e-9
    )


@pytest.mark.parametrize(
    ("theta", "rho", "phi"), [(0.0015, -0.45, 18.0), (0.01, 0.3, 9.0), (0.0058, -0.9, 7.0)]
)
def test_butterfly_density_matches_its_definition(theta: float, rho: float, phi: float) -> None:
    # g(k) = (1 - k w'/(2w))^2 - w'^2/4 (1/w + 1/4) + w''/2, with w', w'' by central differences
    h = 1e-4
    for k in (-0.3, -0.05, 0.0, 0.07, 0.4):

        def w(x: float) -> float:
            return ssvi_w(x, theta, rho, phi)

        w0, w1, w2 = w(k), (w(k + h) - w(k - h)) / (2 * h), (w(k + h) - 2 * w(k) + w(k - h)) / h**2
        g = (1 - k * w1 / (2 * w0)) ** 2 - w1 * w1 / 4 * (1 / w0 + 0.25) + w2 / 2
        assert butterfly_density(k, theta, rho, phi) == pytest.approx(g, abs=1e-5)
