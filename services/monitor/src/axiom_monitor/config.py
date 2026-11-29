"""Monitor settings: a JSON file with no secrets. Secrets come only from the environment."""

import json
from dataclasses import dataclass, fields, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from axiom_options.guards import Limits
from axiom_options.insights import RULES, Band, Rule

STATE_FILE = Path.home() / ".axiom-monitor" / "state.json"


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
    # outbox, alert book, insight holds and the straddle reference; kept outside the repo
    state_file: Path = STATE_FILE
    scrip_master: Path | None = None  # Dhan compact scrip master CSV, for the futures ids
    pass_s: float = 5.0  # seconds between compute passes
    loop_stale_s: float = 30.0  # /tick fails when the last pass is older than this
    feed_stale_s: float = 30.0  # no packet this long during the session: feed stale
    sleep_gap_s: float = 120.0  # a wall-clock gap this long between passes: laptop slept
    insight_rules: tuple[Rule, ...] = RULES  # with any band or hold overrides applied


BAND_FIELDS = {f.name for f in fields(Band)}


def insight_rules(overrides: dict[str, Any]) -> tuple[Rule, ...]:
    """Rules with per-rule band fields and `hold_minutes` replaced; a typo fails, never hides."""
    ids = {r.id for r in RULES}
    for rule_id, over in overrides.items():
        if rule_id not in ids:
            raise ValueError(f"unknown insight rule {rule_id!r}; known: {sorted(ids)}")
        for name in over:
            if name not in BAND_FIELDS | {"hold_minutes"}:
                raise ValueError(f"{rule_id}: unknown field {name!r}")
    out: list[Rule] = []
    for rule in RULES:
        over = dict(overrides.get(rule.id, {}))
        if "hold_minutes" in over:
            rule = replace(rule, hold=timedelta(minutes=float(over.pop("hold_minutes"))))
        if over:
            if rule.band is None:
                raise ValueError(f"{rule.id} has no band to override")
            try:
                band = replace(rule.band, **{k: float(v) for k, v in over.items()})
            except ValueError as e:
                raise ValueError(f"{rule.id}: {e}") from None
            rule = replace(rule, band=band)
        out.append(rule)
    return tuple(out)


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
        state_file=Path(raw["state_file"]).expanduser() if raw.get("state_file") else STATE_FILE,
        scrip_master=Path(raw["scrip_master"]).expanduser() if raw.get("scrip_master") else None,
        pass_s=float(raw.get("pass_s", 5.0)),
        loop_stale_s=float(raw.get("loop_stale_s", 30.0)),
        feed_stale_s=float(raw.get("feed_stale_s", 30.0)),
        sleep_gap_s=float(raw.get("sleep_gap_s", 120.0)),
        insight_rules=insight_rules(raw.get("insights", {})),
    )
