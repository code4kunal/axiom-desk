"""OI build-up classification near spot and the user's strikes (U9, R248).

shortcut: classifier lives here until the charts plan R169 detector exists; then this imports it.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OiMove:
    strike: float
    option: str
    oi_change: float
    price_change: float
    label: str
    near: str  # "spot", "yours" or "both"


def classify(price_change: float, oi_change: float) -> str:
    if oi_change > 0:
        return "long build-up" if price_change > 0 else "short build-up"
    if oi_change < 0:
        return "short covering" if price_change > 0 else "long unwinding"
    return "no change"


def biggest_moves(
    rows: list[tuple[float, str, float, float, float, float]],
    spot: float,
    user_strikes: set[float],
    step: float,
    spot_band: int = 5,
    user_band: int = 2,
    top: int = 6,
) -> list[OiMove]:
    """rows: (strike, option, oi, prev_oi, ltp, prev_close). Largest |OI change| within
    spot_band strikes of spot or user_band strikes of any user strike."""
    out: list[OiMove] = []
    for strike, option, oi, prev_oi, ltp, prev_close in rows:
        by_spot = abs(strike - spot) <= spot_band * step
        by_user = any(abs(strike - u) <= user_band * step for u in user_strikes)
        if not (by_spot or by_user):
            continue
        d_oi, d_px = oi - prev_oi, ltp - prev_close
        near = "both" if by_spot and by_user else ("spot" if by_spot else "yours")
        out.append(OiMove(strike, option, d_oi, d_px, classify(d_px, d_oi), near))
    return sorted(out, key=lambda m: -abs(m.oi_change))[:top]
