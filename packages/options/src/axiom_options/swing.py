"""Swing options ideas, held days to a few weeks (no intraday): vol regime, skew, OI walls,
defined-risk structures with payoff, probability and an exit plan, ranked by EV at realised vol.

Pure, no I/O. Premiums are chain mids; smile IV comes from a fitted SSVI slice.
Quantities are signed units (lots x lot size), so every money figure is per one structure.
Paper only: nothing here can place an order.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from statistics import NormalDist, fmean

from axiom_quant.pricing import black76_price
from axiom_quant.surface import Slice

_N = NormalDist()
MIN_IV_HISTORY = 20  # fewer daily points than this and rank/percentile are not reported


def iv_rank(current: float, history: Sequence[float]) -> float | None:
    """(current - min) / (max - min) over the history, in percent, clipped to [0, 100]."""
    if len(history) < MIN_IV_HISTORY:
        return None
    lo, hi = min(history), max(history)
    if hi <= lo:
        return None
    return min(100.0, max(0.0, 100 * (current - lo) / (hi - lo)))


def iv_percentile(current: float, history: Sequence[float]) -> float | None:
    """Share of history days with IV strictly below the current IV, in percent."""
    if len(history) < MIN_IV_HISTORY:
        return None
    return 100 * sum(h < current for h in history) / len(history)


def trend(closes: Sequence[float]) -> int:
    """+1 when close > SMA20 > SMA50, -1 when close < SMA20 < SMA50, else 0."""
    # shortcut: a plain moving-average view stands in for the user's own directional call
    if len(closes) < 50:
        return 0
    c, s20, s50 = closes[-1], fmean(closes[-20:]), fmean(closes[-50:])
    return 1 if c > s20 > s50 else -1 if c < s20 < s50 else 0


def strike_for_delta(sl: Slice, delta: float, is_call: bool) -> float:
    """Strike whose smile Black-76 |delta| equals `delta` (bisection in log strike)."""
    lo, hi = sl.forward * 0.2, sl.forward * 5.0
    mid = sl.forward
    for _ in range(100):
        mid = math.sqrt(lo * hi)
        too_big = abs(sl.greeks(mid, is_call).delta) > delta
        # call delta falls as the strike rises; |put delta| rises with it
        if too_big == is_call:
            lo = mid
        else:
            hi = mid
    return mid


def risk_reversal_25(sl: Slice) -> float:
    """25-delta risk reversal: call IV minus put IV (negative = puts bid, the usual index skew)."""
    return sl.iv(strike_for_delta(sl, 0.25, True)) - sl.iv(strike_for_delta(sl, 0.25, False))


@dataclass(frozen=True, slots=True)
class Wall:
    strike: float
    side: str
    oi: float
    change: float


def oi_walls(rows: Sequence[tuple[float, str, float, float]], n: int = 3) -> dict[str, list[Wall]]:
    """Top-n strikes per side by OI and by change in OI. rows: (strike, "CE"|"PE", oi, prev_oi)."""
    walls = [Wall(k, s, oi, oi - prev) for k, s, oi, prev in rows]
    out: dict[str, list[Wall]] = {}
    for side in ("CE", "PE"):
        mine = [w for w in walls if w.side == side]
        out[f"{side}_oi"] = sorted(mine, key=lambda w: (-w.oi, w.strike))[:n]
        out[f"{side}_change"] = sorted(mine, key=lambda w: (-w.change, w.strike))[:n]
    return out


@dataclass(frozen=True, slots=True)
class OptLeg:
    strike: float
    is_call: bool
    qty: int  # signed units: + long, - short
    premium: float  # entry price per unit (chain mid)
    t: float  # years to this leg's expiry
    iv: float  # smile IV at the strike; values a leg that outlives the horizon
    expiry: str = ""
    half_spread: float = 0.0

    @property
    def label(self) -> str:
        side = "BUY" if self.qty > 0 else "SELL"
        return (
            f"{side} {abs(self.qty)} {self.expiry} {self.strike:g}{'CE' if self.is_call else 'PE'}"
        )


def horizon(legs: Sequence[OptLeg]) -> float:
    return min(leg.t for leg in legs)


def _value(leg: OptLeg, s: float, h: float, rate: float) -> float:
    rem = leg.t - h
    if rem <= 1e-9:
        return max(s - leg.strike, 0.0) if leg.is_call else max(leg.strike - s, 0.0)
    if s <= 0:
        return 0.0 if leg.is_call else leg.strike * math.exp(-rate * rem)
    return black76_price(s * math.exp(rate * rem), leg.strike, rem, rate, leg.iv, leg.is_call)


def pnl_at(legs: Sequence[OptLeg], s: float, rate: float = 0.0) -> float:
    """P&L at the nearest expiry with the underlying at `s`; later legs at their entry IV."""
    h = horizon(legs)
    return sum(leg.qty * (_value(leg, s, h, rate) - leg.premium) for leg in legs)


@dataclass(frozen=True, slots=True)
class Profile:
    max_profit: float | None  # None = unbounded
    max_loss: float | None  # positive; None = unbounded
    breakevens: tuple[float, ...]
    pop: float  # P(P&L > 0 at the horizon), lognormal around the forward


def _p_below(x: float, forward: float, sd: float) -> float:
    if x <= 0:
        return 0.0
    if math.isinf(x):
        return 1.0
    return _N.cdf((math.log(x / forward) + 0.5 * sd * sd) / sd)


def profile(legs: Sequence[OptLeg], forward: float, sigma: float, rate: float = 0.0) -> Profile:
    h = horizon(legs)
    sd = sigma * math.sqrt(h)
    strikes = {leg.strike for leg in legs}
    if all(abs(leg.t - h) <= 1e-9 for leg in legs):
        # piecewise linear: knots at the strikes, straight line beyond the top one
        pts = sorted({0.0, *strikes})
        slope = float(sum(leg.qty for leg in legs if leg.is_call))
    else:
        # shortcut: a leg outliving the horizon makes P&L curved; a +-6 sd log grid finds the
        # extremes and breakevens to grid precision. Fine for calendars; refine for ratio spreads.
        grid = {forward * math.exp(sd * (i / 100 - 6)) for i in range(1201)}
        pts = sorted(grid | strikes)
        slope = 0.0
    vals = [pnl_at(legs, s, rate) for s in pts]
    bes: list[float] = []
    for (s0, v0), (s1, v1) in pairwise(zip(pts, vals, strict=True)):
        if (v0 < 0 < v1) or (v0 > 0 > v1):
            bes.append(s0 + (s1 - s0) * v0 / (v0 - v1))
    if slope and vals[-1] * slope < 0:
        bes.append(pts[-1] - vals[-1] / slope)
    bounds = [0.0, *bes, math.inf]
    pop = 0.0
    for a, b in pairwise(bounds):
        probe = (a + b) / 2 if math.isfinite(b) else max(a, pts[-1]) * 2 + 1
        if pnl_at(legs, probe, rate) > 0:
            pop += _p_below(b, forward, sd) - _p_below(a, forward, sd)
    return Profile(
        max_profit=None if slope > 0 else max(vals),
        max_loss=None if slope < 0 else max(0.0, -min(vals)),
        breakevens=tuple(bes),
        pop=pop,
    )


def expected_pnl(
    legs: Sequence[OptLeg], forward: float, sigma: float, rate: float = 0.0, buckets: int = 400
) -> float:
    """Mean P&L at the horizon over equal-probability lognormal buckets, zero forward drift."""
    sd = sigma * math.sqrt(horizon(legs))
    zs = (_N.inv_cdf((i + 0.5) / buckets) for i in range(buckets))
    return fmean(pnl_at(legs, forward * math.exp(-0.5 * sd * sd + sd * z), rate) for z in zs)


@dataclass(frozen=True, slots=True)
class ExitPlan:
    take_profit: float  # close when P&L reaches this, per structure
    stop_loss: float  # close when the loss reaches this (positive)
    exit_dte: int  # close at or under this many days to the nearest expiry
    adjust_delta: float | None  # review when a short leg's |delta| exceeds this
    notes: tuple[str, ...]


def plan_for(kind: str, credit: float, max_profit: float, max_loss: float) -> ExitPlan:
    if kind == "credit":
        return ExitPlan(
            0.5 * credit,
            min(credit, max_loss),
            7,
            0.35,
            (
                "take profit at 50% of the credit",
                "stop when the spread is worth 2x the credit",
                "close by 7 DTE (gamma)",
                "short leg |delta| > 0.35: roll the tested side out a week and away, or close it",
            ),
        )
    debit = -credit
    if kind == "debit":
        return ExitPlan(
            0.5 * max_profit,
            0.5 * debit,
            10,
            None,
            (
                "take profit at 50% of max profit",
                "stop at half the debit lost",
                "close by 10 DTE",
                "spot through the short strike with time left: roll both legs up/out",
            ),
        )
    return ExitPlan(
        0.25 * debit,
        0.3 * debit,
        3,
        None,
        (
            "take profit at 25% of the debit",
            "stop at 30% of the debit lost",
            "close 3 days before the front expiry",
            "spot more than one width from the strike: re-centre at the new ATM",
        ),
    )


def check_exit(
    plan: ExitPlan, pnl: float, dte: int, short_abs_deltas: Sequence[float]
) -> list[str]:
    hits: list[str] = []
    if pnl >= plan.take_profit:
        hits.append(f"take profit: P&L {pnl:,.0f} >= {plan.take_profit:,.0f}")
    if pnl <= -plan.stop_loss:
        hits.append(f"stop loss: P&L {pnl:,.0f} <= -{plan.stop_loss:,.0f}")
    if dte <= plan.exit_dte:
        hits.append(f"time exit: {dte} DTE <= {plan.exit_dte}")
    if plan.adjust_delta is not None and any(d > plan.adjust_delta for d in short_abs_deltas):
        worst = max(short_abs_deltas)
        hits.append(f"adjust: short leg |delta| {worst:.2f} > {plan.adjust_delta}")
    return hits


@dataclass(frozen=True, slots=True)
class Expiry:
    label: str  # ISO date
    dte: int
    slice: Slice
    quotes: Mapping[tuple[float, bool], tuple[float, float]]  # clean only: -> (mid, half spread)


def _near(ex: Expiry, target: float, is_call: bool) -> float | None:
    ks = [k for k, c in ex.quotes if c == is_call]
    return min(ks, key=lambda k: (abs(k - target), k)) if ks else None


def _leg(ex: Expiry, strike: float | None, is_call: bool, qty: int) -> OptLeg | None:
    if strike is None or (strike, is_call) not in ex.quotes:
        return None
    mid, half = ex.quotes[(strike, is_call)]
    sl = ex.slice
    return OptLeg(strike, is_call, qty, mid, sl.t, sl.iv(strike), ex.label, half)


def _vertical(
    ex: Expiry, lot: int, is_call: bool, short_delta: float, width: float
) -> list[OptLeg] | None:
    """Short the delta strike, buy the wing `width` further out."""
    ks = _near(ex, strike_for_delta(ex.slice, short_delta, is_call), is_call)
    if ks is None:
        return None
    kl = _near(ex, ks + width if is_call else ks - width, is_call)
    if kl is None or kl == ks:
        return None
    legs = [_leg(ex, ks, is_call, -lot), _leg(ex, kl, is_call, lot)]
    return [x for x in legs if x] if all(legs) else None


def _debit(ex: Expiry, lot: int, is_call: bool) -> list[OptLeg] | None:
    """Buy the ~50 delta, sell the ~25 delta on the same side."""
    kb = _near(ex, strike_for_delta(ex.slice, 0.50, is_call), is_call)
    ks = _near(ex, strike_for_delta(ex.slice, 0.25, is_call), is_call)
    if kb is None or ks is None or kb == ks:
        return None
    legs = [_leg(ex, kb, is_call, lot), _leg(ex, ks, is_call, -lot)]
    return [x for x in legs if x] if all(legs) else None


def candidates(
    ex: Expiry, lot: int, back: Expiry | None, direction: int, allowed: set[str]
) -> list[tuple[str, str, list[OptLeg]]]:
    """(kind, name, legs) for each structure the regime allows and the chain can quote cleanly."""
    width = 0.02 * ex.slice.forward
    out: list[tuple[str, str, list[OptLeg]]] = []
    if "credit" in allowed:
        put = _vertical(ex, lot, False, 0.20, width)
        call = _vertical(ex, lot, True, 0.20, width)
        if put and direction >= 0:
            out.append(("credit", "bull put spread", put))
        if call and direction <= 0:
            out.append(("credit", "bear call spread", call))
        p16, c16 = _vertical(ex, lot, False, 0.16, width), _vertical(ex, lot, True, 0.16, width)
        if p16 and c16 and direction == 0:
            out.append(("credit", "iron condor", p16 + c16))
    if "debit" in allowed and direction:
        legs = _debit(ex, lot, direction > 0)
        if legs:
            out.append(("debit", "bull call spread" if direction > 0 else "bear put spread", legs))
    if "calendar" in allowed and back is not None:
        k = _near(ex, ex.slice.forward, True)
        front, far = _leg(ex, k, True, -lot), _leg(back, k, True, lot)
        if front and far:
            out.append(("calendar", "call calendar", [front, far]))
    return out


def allowed_kinds(vrp: float, ivr: float | None) -> set[str]:
    """Rich vol (IV over RV, rank not low) sells premium; cheap vol buys it."""
    kinds: set[str] = set()
    if vrp > 0 and (ivr is None or ivr >= 40):
        kinds.add("credit")
    if vrp < 0 or (ivr is not None and ivr <= 25):
        kinds |= {"debit", "calendar"}
    return kinds


@dataclass(frozen=True, slots=True)
class Idea:
    underlying: str
    kind: str  # credit | debit | calendar
    name: str
    expiry: str
    dte: int
    legs: tuple[OptLeg, ...]
    credit: float  # + received, - paid, per structure at mids
    profile: Profile
    pop_rv: float
    ev_rv: float  # expected P&L at realised vol, net of half-spreads
    margin: float
    score: float  # ev_rv / max loss
    plan: ExitPlan

    @property
    def key(self) -> str:
        return f"{self.underlying}|{self.name}|" + ",".join(leg.label for leg in self.legs)


def evaluate(
    underlying: str,
    kind: str,
    name: str,
    legs: Sequence[OptLeg],
    ex: Expiry,
    rvs: Sequence[float],
    rate: float,
) -> Idea | None:
    """Score one structure. Selling uses the highest RV, buying the lowest, so edge is robust."""
    f, atm = ex.slice.forward, ex.slice.iv(ex.slice.forward)
    prof = profile(legs, f, atm, rate)
    if prof.max_loss is None or prof.max_profit is None or prof.max_loss <= 0:
        return None  # undefined risk is never suggested
    rv = max(rvs) if kind == "credit" else min(rvs)
    cost = sum(abs(leg.qty) * leg.half_spread for leg in legs)
    ev = expected_pnl(legs, f, rv, rate) - cost
    credit = -sum(leg.qty * leg.premium for leg in legs)
    # shortcut: NSE SPAN + exposure margin is not computed; a hedged spread's margin is taken as
    # its max loss (credit) or its debit. UNVERIFIED against Dhan's margin calculator.
    margin = prof.max_loss if kind == "credit" else -credit
    return Idea(
        underlying,
        kind,
        name,
        ex.label,
        ex.dte,
        tuple(legs),
        credit,
        prof,
        profile(legs, f, rv, rate).pop,
        ev,
        margin,
        ev / prof.max_loss,
        plan_for(kind, credit, prof.max_profit, prof.max_loss),
    )


def rank(ideas: Sequence[Idea]) -> list[Idea]:
    """Positive expected value at RV only, best return on risk first."""
    return sorted((i for i in ideas if i.score > 0), key=lambda i: (-i.score, i.key))
