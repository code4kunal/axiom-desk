from datetime import date, datetime

import pytest
from axiom_data.vendors.dhan import Chain, Side
from axiom_options.metrics import (
    FutureQuote,
    basis,
    futures_buildup,
    locked_straddle,
    max_pain,
    pcr,
    straddle,
)

EXP = date(2026, 11, 26)
AS_OF = datetime(2026, 11, 22, 15, 30)


def side(oi: float, vol: float = 0.0, bid: float = 0.0, ask: float = 0.0, ltp: float = 0.0) -> Side:
    return Side(1, bid, ask, ltp, 0.0, oi, 0.0, vol, 0.0, 0.0)


def chain(spot: float, rows: dict[float, dict[str, Side]]) -> Chain:
    return Chain(spot=spot, strikes=rows)


def quoted(c: tuple[float, float], p: tuple[float, float]) -> dict[str, Side]:
    return {"CE": side(1, bid=c[0], ask=c[1]), "PE": side(1, bid=p[0], ask=p[1])}


OI_CHAIN = chain(
    100.0,
    {
        90.0: {"CE": side(10, 1), "PE": side(50, 4)},
        100.0: {"CE": side(30, 2), "PE": side(20, 3)},
        110.0: {"CE": side(40, 5), "PE": side(5, 1)},
        120.0: {"CE": side(70, 1)},  # no put side
    },
)


def test_max_pain_matches_brute_force_and_skips_one_sided() -> None:
    strikes = [90.0, 100.0, 110.0]
    ce = {90.0: 10, 100.0: 10, 110.0: 10}
    pe = {90.0: 5, 100.0: 5, 110.0: 5}
    rows = {k: {"CE": side(ce[k]), "PE": side(pe[k])} for k in strikes}
    rows[120.0] = {"CE": side(70)}  # no put side

    def payout(s: float) -> float:
        return sum(ce[k] * max(0.0, s - k) + pe[k] * max(0.0, k - s) for k in strikes)

    expected = min(strikes, key=lambda s: (payout(s), s))
    res = max_pain(chain(100.0, rows), EXP, AS_OF)
    assert res.strike == expected == 90.0
    assert res.skipped_strikes == (120.0,)
    assert res.expiry == EXP
    assert res.oi_as_of == AS_OF


def test_pcr_by_oi_and_volume() -> None:
    res = pcr(OI_CHAIN, EXP, AS_OF)
    assert res.by_oi == pytest.approx(75 / 150)
    assert res.by_volume == pytest.approx(8 / 9)
    assert res.expiry == EXP
    assert res.oi_as_of == AS_OF


def test_straddle_follows_spot() -> None:
    rows = {
        100.0: quoted((9, 11), (9, 11)),
        110.0: quoted((4, 6), (14, 16)),
    }
    lo = straddle(chain(101.0, rows), EXP, AS_OF)
    hi = straddle(chain(109.0, rows), EXP, AS_OF)
    assert (lo.strike, lo.premium) == (100.0, 20.0)
    assert (hi.strike, hi.premium) == (110.0, 20.0)
    assert not lo.from_ltp


def test_straddle_tie_picks_lower_strike_and_ltp_fallback_is_flagged() -> None:
    rows = {
        110.0: {"CE": side(1, ltp=5), "PE": side(1, ltp=7)},
        100.0: {"CE": side(1, ltp=8), "PE": side(1, ltp=6)},
    }
    res = straddle(chain(105.0, rows), EXP, AS_OF)
    assert res.strike == 100.0
    assert res.premium == 14.0
    assert res.from_ltp


def test_locked_decay_unchanged_by_spot_move() -> None:
    rows = {100.0: quoted((9, 11), (7, 9))}  # premium 18
    a = locked_straddle(chain(100.0, rows), 100.0, 25.0, EXP, AS_OF)
    b = locked_straddle(chain(140.0, rows), 100.0, 25.0, EXP, AS_OF)
    assert a == b
    assert a.premium == 18.0
    assert a.decay == 7.0
    assert a.decay_pct == pytest.approx(0.28)


def test_basis_points_and_annualised() -> None:
    b = basis(24_000.0, 24_060.0, date(2026, 12, 22), date(2026, 11, 22), AS_OF)
    assert b.points == 60.0
    assert b.days == 30
    assert b.annualised_pct == pytest.approx(60 / 24_000 * 365 / 30 * 100)


def test_basis_on_expiry_day_does_not_divide_by_zero() -> None:
    b = basis(24_000.0, 24_005.0, EXP, EXP, AS_OF)
    assert b.points == 5.0
    assert b.days == 0
    assert b.annualised_pct is None


def test_buildup_near_only_and_combined_in_expiry_week() -> None:
    near = FutureQuote(ltp=102.0, prev_close=100.0, oi=1000.0, prev_oi=900.0, expiry=EXP)
    nxt = FutureQuote(
        ltp=103.0, prev_close=101.0, oi=500.0, prev_oi=800.0, expiry=date(2026, 12, 31)
    )
    plain = futures_buildup(near, nxt, False, AS_OF)
    assert (plain.scope, plain.oi_change, plain.label) == ("near", 100.0, "long build-up")
    wk = futures_buildup(near, nxt, True, AS_OF)
    assert wk.scope == "combined"
    assert wk.oi_change == (1000 + 500) - (900 + 800)  # -200
    assert wk.label == "short covering"  # price up, combined OI down
    assert wk.expiry == EXP
    assert wk.oi_as_of == AS_OF


def test_expiry_week_needs_next_contract() -> None:
    near = FutureQuote(ltp=1.0, prev_close=1.0, oi=1.0, prev_oi=1.0, expiry=EXP)
    with pytest.raises(ValueError):
        futures_buildup(near, None, True, AS_OF)
