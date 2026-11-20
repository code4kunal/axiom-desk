"""Monitor settings: a JSON file with no secrets. Secrets come only from the environment."""

import json
from dataclasses import dataclass
from pathlib import Path

from axiom_options.guards import Limits


@dataclass(frozen=True, slots=True)
class Underlying:
    name: str  # also the trading-symbol prefix used to match futures legs
    scrip: int
    seg: str
    instrument: str  # Dhan historical-data instrument, e.g. INDEX
    strike_step: float
    watch_nearest_expiry: bool


@dataclass(frozen=True, slots=True)
class Config:
    rate: float
    underlyings: tuple[Underlying, ...]
    limits: Limits
    low_quality_spread: float  # (ask - bid) / mid above this marks a quote low quality (R230)


def load(path: Path) -> Config:
    raw = json.loads(path.read_text())
    lim = raw["limits"]
    return Config(
        rate=float(raw["rate"]),
        underlyings=tuple(
            Underlying(
                u["name"],
                int(u["scrip"]),
                u["seg"],
                u["instrument"],
                float(u["strike_step"]),
                bool(u.get("watch_nearest_expiry", True)),
            )
            for u in raw["underlyings"]
        ),
        limits=Limits(
            float(lim["max_loss"]),
            float(lim["max_abs_delta"]),
            float(lim["max_abs_gamma"]),
            float(lim.get("escalation", 1.5)),
        ),
        low_quality_spread=float(raw.get("low_quality_spread", 0.2)),
    )
