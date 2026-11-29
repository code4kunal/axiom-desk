import math
from statistics import NormalDist

import pytest
from axiom_options.swing import (
    Expiry,
    OptLeg,
    allowed_kinds,
    candidates,
    check_exit,
    evaluate,
    expected_pnl,
    iv_percentile,
    iv_rank,
    oi_walls,
    plan_for,
    profile,
    rank,
    risk_reversal_25,
    strike_for_delta,
    trend,
)
from axiom_options.vol import vrp
from axiom_quant.pricing import black76_price
from axiom_quant.surface import Slice

N = NormalDist()
T = 30 / 365


def leg(k: float, call: bool, qty: int, prem: float, t: float = T, iv: float = 0.2) -> OptLeg:
    return OptLeg(k, call, qty, prem, t, iv)


def flat(sigma: float, f: float = 100.0, t: float = T, rho: float = 0.0) -> Slice:
    # SSVI with rho = 0 and phi -> 0 is flat: w = theta
    return Slice(f, t, 0.0, sigma * sigma * t, rho, 1e-9 if rho == 0 else 1.0, 0.0, ())


def p_above(x: float, f: float, sigma: float, t: float) -> float:
    sd = sigma * math.sqrt(t)
    return 1 - N.cdf((math.log(x / f) + 0.5 * sd * sd) / sd)


def test_iv_rank_and_percentile_by_hand() -> None:
    hist = [0.10 + 0.01 * i for i in range(21)]  # 0.10 .. 0.30
    assert iv_rank(0.25, hist) == pytest.approx(75.0)
    assert iv_rank(0.40, hist) == 100.0  # clipped
    assert iv_percentile(0.25, hist) == pytest.approx(100 * 15 / 21)
    assert iv_rank(0.25, hist[:19]) is None  # too little history
    assert iv_rank(0.2, [0.2] * 30) is None  # flat history has no range


def test_vrp_is_iv_minus_rv() -> None:
    assert vrp(0.15, 0.11) == pytest.approx(0.04)
    assert vrp(0.10, 0.12) == pytest.approx(-0.02)


def test_bull_put_spread_payoff_and_pop() -> None:
    legs = [leg(100, False, -10, 4.0), leg(95, False, 10, 2.0)]  # credit 2 per unit
    p = profile(legs, 100.0, 0.2)
    assert p.max_profit == pytest.approx(20.0)
    assert p.max_loss == pytest.approx(30.0)
    assert p.breakevens == pytest.approx((98.0,))
    assert p.pop == pytest.approx(p_above(98.0, 100.0, 0.2, T))


def test_iron_condor_two_breakevens() -> None:
    legs = [
        leg(95, False, -1, 1.5),
        leg(90, False, 1, 0.5),
        leg(105, True, -1, 1.5),
        leg(110, True, 1, 0.5),
    ]  # credit 2
    p = profile(legs, 100.0, 0.2)
    assert p.max_profit == pytest.approx(2.0)
    assert p.max_loss == pytest.approx(3.0)
    assert p.breakevens == pytest.approx((93.0, 107.0))
    inside = p_above(93.0, 100, 0.2, T) - p_above(107.0, 100, 0.2, T)
    assert p.pop == pytest.approx(inside)


def test_unbounded_sides_are_none() -> None:
    assert profile([leg(100, True, 1, 3.0)], 100.0, 0.2).max_profit is None
    short = profile([leg(100, True, -1, 3.0)], 100.0, 0.2)
    assert short.max_loss is None
    assert short.max_profit == pytest.approx(3.0)
    assert short.breakevens == pytest.approx((103.0,))


def test_long_put_is_bounded_both_ways() -> None:
    p = profile([leg(100, False, 1, 3.0)], 100.0, 0.2)
    assert p.max_profit == pytest.approx(97.0)
    assert p.max_loss == pytest.approx(3.0)
    assert p.breakevens == pytest.approx((97.0,))


def test_undefined_risk_is_never_an_idea() -> None:
    ex = _expiry(0.2)
    naked = [OptLeg(110.0, True, -1, ex.quotes[(110.0, True)][0], ex.slice.t, 0.2, "E1")]
    assert evaluate("X", "credit", "naked call", naked, ex, [0.1], 0.0) is None


def test_expected_pnl_of_fairly_priced_call_is_zero() -> None:
    fair = black76_price(100.0, 100.0, T, 0.0, 0.2, True)
    legs = [leg(100, True, 1, fair)]
    assert expected_pnl(legs, 100.0, 0.2) == pytest.approx(0.0, abs=0.01 * fair)
    assert expected_pnl(legs, 100.0, 0.3) > 0.25 * fair  # realised above implied: long wins


def test_calendar_is_bounded_and_loses_at_most_its_debit() -> None:
    back_t = 2 * T
    front = black76_price(100, 100, T, 0.0, 0.2, True)
    back = black76_price(100, 100, back_t, 0.0, 0.2, True)
    legs = [leg(100, True, -1, front), leg(100, True, 1, back, back_t, 0.2)]
    p = profile(legs, 100.0, 0.2)
    assert p.max_loss is not None and p.max_loss <= back - front + 1e-9
    assert p.max_profit is not None and p.max_profit > 0
    assert len(p.breakevens) == 2


def test_strike_for_delta_matches_closed_form_on_flat_vol() -> None:
    sl = flat(0.2)
    sd = 0.2 * math.sqrt(T)
    # rate 0: call delta = N(d1) -> d1 = N^-1(0.25)
    want = 100 * math.exp(-N.inv_cdf(0.25) * sd + 0.5 * sd * sd)
    assert strike_for_delta(sl, 0.25, True) == pytest.approx(want, rel=1e-9)
    assert abs(sl.greeks(strike_for_delta(sl, 0.25, False), False).delta) == pytest.approx(0.25)


def test_risk_reversal_sign() -> None:
    assert risk_reversal_25(flat(0.2)) == pytest.approx(0.0, abs=1e-9)
    assert risk_reversal_25(flat(0.2, rho=-0.5)) < 0  # puts over calls


def test_oi_walls_pick_largest() -> None:
    rows = [
        (100.0, "CE", 50.0, 10.0),
        (105.0, "CE", 90.0, 85.0),
        (95.0, "PE", 70.0, 0.0),
        (90.0, "PE", 20.0, 30.0),
    ]
    w = oi_walls(rows, n=1)
    assert [x.strike for x in w["CE_oi"]] == [105.0]
    assert [x.strike for x in w["CE_change"]] == [100.0]
    assert [x.strike for x in w["PE_change"]] == [95.0]
    assert w["PE_change"][0].change == 70.0


def test_check_exit_each_trigger() -> None:
    plan = plan_for("credit", credit=100.0, max_profit=100.0, max_loss=400.0)
    assert check_exit(plan, 10.0, 20, [0.2]) == []
    assert check_exit(plan, 50.0, 20, [0.2])[0].startswith("take profit")
    assert check_exit(plan, -100.0, 20, [0.2])[0].startswith("stop loss")
    assert check_exit(plan, 0.0, 7, [0.2])[0].startswith("time exit")
    assert check_exit(plan, 0.0, 20, [0.36])[0].startswith("adjust")


def test_regime_maps_to_structures() -> None:
    assert allowed_kinds(0.03, 70.0) == {"credit"}
    assert allowed_kinds(0.03, None) == {"credit"}  # no IV history yet: VRP alone decides
    assert allowed_kinds(0.03, 20.0) == {"debit", "calendar"}  # rich to RV, cheap to its year
    assert allowed_kinds(-0.02, 50.0) == {"debit", "calendar"}
    assert allowed_kinds(0.03, 30.0) == set()


def test_trend() -> None:
    up = [100 + i for i in range(60)]
    assert trend(up) == 1
    assert trend(up[::-1]) == -1
    assert trend(up[:40]) == 0


def _expiry(sigma: float, dte: int = 30, label: str = "E1") -> Expiry:
    t = dte / 365
    sl = flat(sigma, 100.0, t)
    q = {
        (float(k), c): (black76_price(100, k, t, 0.0, sigma, c), 0.0)
        for k in range(80, 121)
        for c in (True, False)
    }
    return Expiry(label, dte, sl, q)


def test_credit_spreads_score_positive_only_when_iv_beats_rv() -> None:
    ex = _expiry(0.2)
    built = candidates(ex, 1, None, 0, {"credit"})
    assert {n for _, n, _ in built} == {"bull put spread", "bear call spread", "iron condor"}
    rich = [evaluate("X", k, n, legs, ex, [0.12, 0.14], 0.0) for k, n, legs in built]
    cheap = [evaluate("X", k, n, legs, ex, [0.25, 0.28], 0.0) for k, n, legs in built]
    assert all(i is not None and i.score > 0 for i in rich)
    assert all(i is not None and i.score < 0 for i in cheap)
    assert rank([i for i in cheap if i]) == []


def test_credit_uses_highest_rv_and_net_of_spread_cost() -> None:
    ex = _expiry(0.2)
    assert [n for _, n, _ in candidates(ex, 1, None, 1, {"credit"})] == ["bull put spread"]
    assert [n for _, n, _ in candidates(ex, 1, None, -1, {"credit"})] == ["bear call spread"]
    _, n, legs = candidates(ex, 1, None, 1, {"credit"})[0]
    # one RV above IV must kill the edge for a seller
    idea = evaluate("X", "credit", n, legs, ex, [0.10, 0.25], 0.0)
    assert idea is not None and idea.score < 0
    costly = [OptLeg(x.strike, x.is_call, x.qty, x.premium, x.t, x.iv, x.expiry, 1.0) for x in legs]
    cheap_fill = evaluate("X", "credit", n, legs, ex, [0.12], 0.0)
    dear_fill = evaluate("X", "credit", n, costly, ex, [0.12], 0.0)
    assert cheap_fill is not None and dear_fill is not None
    assert dear_fill.ev_rv == pytest.approx(cheap_fill.ev_rv - 2.0)


def test_debit_and_calendar_built_when_vol_is_cheap() -> None:
    ex, back = _expiry(0.2), _expiry(0.2, 60, "E2")
    built = candidates(ex, 1, back, 1, {"debit", "calendar"})
    assert [n for _, n, _ in built] == ["bull call spread", "call calendar"]
    debit = evaluate("X", *built[0], ex, [0.28, 0.3], 0.0)
    assert debit is not None and debit.credit < 0 and debit.margin == pytest.approx(-debit.credit)
