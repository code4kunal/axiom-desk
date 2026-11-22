"""Nifty option-chain market metrics: ATM straddle, PCR, max pain, basis, futures build-up.

Pure functions over a chain shaped like axiom_data's Chain/Side (structural, no import).
The caller picks the expiry slice and passes it with the as-of time of the OI snapshot.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from axiom_options.positioning import classify


class SideLike(Protocol):
    @property
    def bid(self) -> float: ...
    @property
    def ask(self) -> float: ...
    @property
    def ltp(self) -> float: ...
    @property
    def oi(self) -> float: ...
    @property
    def volume(self) -> float: ...


class ChainLike(Protocol):
    @property
    def spot(self) -> float: ...
    @property
    def strikes(self) -> Mapping[float, Mapping[str, SideLike]]: ...


def _mid(s: SideLike) -> tuple[float, bool]:
    """(price, from_ltp). Mid of a valid two-sided quote, else last trade."""
    if s.bid > 0 and s.ask >= s.bid:
        return (s.bid + s.ask) / 2, False
    return s.ltp, True


@dataclass(frozen=True, slots=True)
class Straddle:
    expiry: date
    oi_as_of: datetime
    strike: float
    premium: float
    from_ltp: bool  # a leg had no valid bid/ask; priced at last trade


@dataclass(frozen=True, slots=True)
class LockedStraddle:
    expiry: date
    oi_as_of: datetime
    strike: float
    premium: float
    ref_premium: float
    decay: float  # ref - now, in points; positive = premium lost
    decay_pct: float
    from_ltp: bool


def _straddle_at(chain: ChainLike, strike: float) -> tuple[float, bool]:
    legs = chain.strikes[strike]
    (c, c_ltp), (p, p_ltp) = _mid(legs["CE"]), _mid(legs["PE"])
    return c + p, c_ltp or p_ltp


def straddle(chain: ChainLike, expiry: date, oi_as_of: datetime) -> Straddle:
    """Current ATM: strike nearest spot among strikes with both sides; exact tie -> lower strike."""
    both = [k for k, v in chain.strikes.items() if "CE" in v and "PE" in v]
    if not both:
        raise ValueError("no strike has both sides")
    k = min(both, key=lambda s: (abs(s - chain.spot), s))
    premium, from_ltp = _straddle_at(chain, k)
    return Straddle(expiry, oi_as_of, k, premium, from_ltp)


def locked_straddle(
    chain: ChainLike, strike: float, ref_premium: float, expiry: date, oi_as_of: datetime
) -> LockedStraddle:
    """Decay at a caller-locked strike; depends on premiums only, not spot."""
    if ref_premium <= 0:
        raise ValueError("ref_premium must be positive")
    premium, from_ltp = _straddle_at(chain, strike)
    decay = ref_premium - premium
    return LockedStraddle(
        expiry, oi_as_of, strike, premium, ref_premium, decay, decay / ref_premium, from_ltp
    )


@dataclass(frozen=True, slots=True)
class Pcr:
    expiry: date
    oi_as_of: datetime
    by_oi: float | None  # None when call total is zero
    by_volume: float | None


def pcr(chain: ChainLike, expiry: date, oi_as_of: datetime) -> Pcr:
    """Put/call ratio over every listed side (one-sided strikes still count)."""
    sides = [(k, s) for v in chain.strikes.values() for k, s in v.items()]

    def ratio(attr: str) -> float | None:
        c = sum(getattr(s, attr) for k, s in sides if k == "CE")
        p = sum(getattr(s, attr) for k, s in sides if k == "PE")
        return p / c if c > 0 else None

    return Pcr(expiry, oi_as_of, ratio("oi"), ratio("volume"))


@dataclass(frozen=True, slots=True)
class MaxPain:
    expiry: date
    oi_as_of: datetime
    strike: float
    skipped_strikes: tuple[float, ...]  # missing a CE or PE side


def max_pain(chain: ChainLike, expiry: date, oi_as_of: datetime) -> MaxPain:
    """Strike minimising total writer payout over listed strikes; ties -> lower strike."""
    full = {
        k: (v["CE"].oi, v["PE"].oi) for k, v in chain.strikes.items() if "CE" in v and "PE" in v
    }
    if not full:
        raise ValueError("no strike has both sides")

    def payout(s: float) -> float:
        return sum(c * max(0.0, s - k) + p * max(0.0, k - s) for k, (c, p) in full.items())

    best = min(full, key=lambda s: (payout(s), s))
    skipped = tuple(sorted(k for k in chain.strikes if k not in full))
    return MaxPain(expiry, oi_as_of, best, skipped)


@dataclass(frozen=True, slots=True)
class Basis:
    expiry: date
    oi_as_of: datetime
    points: float
    days: int
    annualised_pct: float | None  # None on expiry day (0 days)


def basis(spot: float, future: float, expiry: date, today: date, oi_as_of: datetime) -> Basis:
    """Futures minus spot; annualised on calendar days to expiry, undefined on expiry day."""
    days = (expiry - today).days
    if days < 0:
        raise ValueError("expiry is in the past")
    points = future - spot
    ann = points / spot * 365 / days * 100 if days > 0 else None
    return Basis(expiry, oi_as_of, points, days, ann)


@dataclass(frozen=True, slots=True)
class FutureQuote:
    ltp: float
    prev_close: float
    oi: float
    prev_oi: float
    expiry: date


@dataclass(frozen=True, slots=True)
class Buildup:
    expiry: date  # near-month expiry
    oi_as_of: datetime
    scope: str  # "near" or "combined" (near + next OI, expiry week)
    price_change: float  # near contract
    oi_change: float
    label: str


def futures_buildup(
    near: FutureQuote, next_: FutureQuote | None, expiry_week: bool, oi_as_of: datetime
) -> Buildup:
    """Expiry week sums near+next OI (OI rolls between them); price move is the near contract's."""
    if expiry_week:
        if next_ is None:
            raise ValueError("expiry week needs the next-month contract")
        d_oi = (near.oi + next_.oi) - (near.prev_oi + next_.prev_oi)
        scope = "combined"
    else:
        d_oi = near.oi - near.prev_oi
        scope = "near"
    d_px = near.ltp - near.prev_close
    return Buildup(near.expiry, oi_as_of, scope, d_px, d_oi, classify(d_px, d_oi))
