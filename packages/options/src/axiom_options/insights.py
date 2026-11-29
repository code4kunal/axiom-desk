"""Rule table that turns computed numbers into short labelled sentences. No language model.

Read-only monitor text: an insight says what changed and prints the number it rests on; it never
suggests an order. The caller evaluates one rule per closed bar, with that bar's close time.
Enter/exit bands stop flapping on a threshold; a change within a rule's hold of the last insight
waits and fires after the hold only if it still holds. State round-trips through JSON.
"""

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import cast

Inputs = Mapping[str, float | str | None]
State = str | float  # band zone ("high"/"mid"/"low"), build-up label, or max-pain anchor strike


@dataclass(frozen=True, slots=True)
class Band:
    """Zones: high from `hi_enter` until below `hi_exit`; low from `lo_enter` to above `lo_exit`."""

    hi_enter: float = math.inf
    hi_exit: float = math.inf
    lo_enter: float = -math.inf
    lo_exit: float = -math.inf

    def __post_init__(self) -> None:
        if self.hi_exit > self.hi_enter or self.lo_exit < self.lo_enter:
            raise ValueError("an exit level must sit inside its enter level")

    def zone(self, v: float, cur: State | None) -> str:
        if cur == "high" and v >= self.hi_exit:
            return "high"
        if cur == "low" and v <= self.lo_exit:
            return "low"
        if v >= self.hi_enter:
            return "high"
        if v <= self.lo_enter:
            return "low"
        return "mid"


def _cross(width: float) -> Band:
    """Two zones around zero: a sign change needs to clear `width` the other way."""
    return Band(width, -width, -width, width)


@dataclass(frozen=True, slots=True)
class Rule:
    """Exactly one of `band` (numeric zones), `step` (anchor shift) or `label_input` (category).

    `templates` maps the new state to its sentence; step and label rules use the key "*".
    A band zone with no template is moved to silently.
    """

    id: str
    inputs: tuple[str, ...]
    value: Callable[[Inputs], float]  # the number the sentence rests on
    fmt: str
    templates: Mapping[str, str]
    eod: bool = False  # end-of-day report; the only kind allowed to name participants
    hold: timedelta = timedelta(minutes=15)
    band: Band | None = None
    step: float | None = None
    label_input: str | None = None

    def __post_init__(self) -> None:
        if sum(x is not None for x in (self.band, self.step, self.label_input)) != 1:
            raise ValueError(f"{self.id}: set exactly one of band, step, label_input")


@dataclass(frozen=True, slots=True)
class Insight:
    rule_id: str
    at: datetime  # close of the bar it was evaluated on
    state: State
    text: str
    value: float


def _f(x: Inputs, key: str) -> float:
    v = x[key]
    if isinstance(v, str) or v is None:
        raise TypeError(f"{key} must be a number")
    return float(v)


def _kalman(tf: str, label: str) -> Rule:
    fast, slow = f"kalman_fast_{tf}", f"kalman_slow_{tf}"
    lines = (
        f"{label} Kalman fast line {{{fast}:,.1f}} crossed {{dir}} the slow line {{{slow}:,.1f}}"
    )
    tail = ", gap {value}%. Indicator not backtested."
    return Rule(
        id=f"kalman_cross_{tf}",
        inputs=(fast, slow),
        value=lambda x: (_f(x, fast) - _f(x, slow)) / _f(x, slow) * 100,
        fmt="+.2f",
        templates={
            "high": lines.replace("{dir}", "above") + tail,
            "low": lines.replace("{dir}", "below") + tail,
        },
        band=_cross(0.05),
    )


def _participant(p: str) -> Rule:
    key = f"{p.lower()}_net_futures_change"
    head = f"{p} net index futures changed {{value}} contracts day on day, past "
    tail = " (end-of-day participant data, as of {as_of})."
    return Rule(
        id=f"{p.lower()}_futures_swing",
        inputs=(key,),
        value=lambda x: _f(x, key),
        fmt="+,.0f",
        templates={
            "high": head + "{hi_enter:+,.0f}" + tail,
            "low": head + "{lo_enter:+,.0f}" + tail,
        },
        eod=True,
        band=Band(20_000, 10_000, -20_000, -10_000),
    )


_OI = " (intraday OI, a proxy)."
RULES: tuple[Rule, ...] = (
    _kalman("daily", "Daily"),
    _kalman("5m", "5-minute"),
    Rule(
        id="straddle_decay",
        inputs=("straddle_decay_pct", "straddle_premium"),
        value=lambda x: _f(x, "straddle_decay_pct") * 100,
        fmt=".1f",
        templates={
            "high": "Locked straddle has lost {value}% since the lock, now "
            "{straddle_premium:,.1f} pts; past the {hi_enter:.0f}% band.",
            "mid": "Locked straddle decay is back under {hi_exit:.0f}% at {value}%, now "
            "{straddle_premium:,.1f} pts.",
        },
        band=Band(hi_enter=30.0, hi_exit=25.0),
    ),
    Rule(
        id="pcr_oi",
        inputs=("pcr_oi",),
        value=lambda x: _f(x, "pcr_oi"),
        fmt=".2f",
        templates={
            "high": "Put-call ratio by OI rose to {value}, above {hi_enter:.2f}" + _OI,
            "low": "Put-call ratio by OI fell to {value}, below {lo_enter:.2f}" + _OI,
            "mid": "Put-call ratio by OI is back inside {lo_exit:.2f} to {hi_exit:.2f} at {value}"
            + _OI,
        },
        band=Band(1.3, 1.2, 0.7, 0.8),
    ),
    Rule(
        id="max_pain_shift",
        inputs=("max_pain_strike",),
        value=lambda x: _f(x, "max_pain_strike"),
        fmt=",.0f",
        templates={"*": "Max pain moved to {value} from {prev}" + _OI},
        step=100.0,
    ),
    Rule(
        id="basis_negative",
        inputs=("basis_points",),
        value=lambda x: _f(x, "basis_points"),
        fmt="+.1f",
        templates={
            "low": "Futures basis turned negative at {value} pts: the future trades below spot "
            "(intraday, a proxy).",
            "mid": "Futures basis is back above {lo_exit:+.1f} pts at {value} pts "
            "(intraday, a proxy).",
        },
        band=Band(lo_enter=-1.0, lo_exit=2.0),
    ),
    Rule(
        id="buildup_change",
        inputs=("buildup_label", "buildup_scope", "buildup_oi_change", "buildup_price_change"),
        value=lambda x: _f(x, "buildup_oi_change"),
        fmt="+,.0f",
        templates={
            "*": "Futures build-up changed to {buildup_label}: {buildup_scope} OI {value}, "
            "price {buildup_price_change:+,.1f}" + _OI
        },
        label_input="buildup_label",
    ),
    _participant("FII"),
    _participant("DII"),
    Rule(
        id="vrp_sign",
        inputs=("vrp",),
        value=lambda x: _f(x, "vrp") * 100,  # fraction in, vol points out
        fmt="+.1f",
        templates={
            "high": "VRP turned positive: ATM IV minus 20-day realised vol is {value} vol pts.",
            "low": "VRP turned negative: ATM IV minus 20-day realised vol is {value} vol pts "
            "(IV below RV).",
        },
        band=_cross(0.5),
    ),
)


def _key(rule: Rule, state: State) -> str:
    return state if rule.band is not None and isinstance(state, str) else "*"


def render(
    rule: Rule, state: State, inputs: Inputs, at: datetime, prev: State | None = None
) -> str:
    fields: dict[str, object] = {**inputs, "as_of": at.date().isoformat()}
    fields["value"] = format(rule.value(inputs), rule.fmt)
    if rule.band is not None:
        fields |= asdict(rule.band)
    if isinstance(prev, float):
        fields["prev"] = format(prev, rule.fmt)
    return rule.templates[_key(rule, state)].format(**fields)


def _next(rule: Rule, inputs: Inputs, v: float, cur: State | None) -> State:
    if rule.band is not None:
        return rule.band.zone(v, cur)
    if rule.step is not None:
        return v if not isinstance(cur, float) or abs(v - cur) >= rule.step else cur
    return str(inputs[cast(str, rule.label_input)])


@dataclass(slots=True)
class _Track:
    cond: State  # the condition now, after hysteresis
    told: State  # what the last insight (or the silent baseline) said
    told_at: datetime | None  # None until the first insight
    last_bar: datetime


@dataclass
class InsightBook:
    rules: tuple[Rule, ...] = RULES
    _tracks: dict[str, _Track] = field(default_factory=dict[str, _Track])

    def evaluate(self, rule_id: str, bar_close: datetime, inputs: Inputs) -> Insight | None:
        """One closed bar for one rule. The first bar sets a silent baseline.

        A bar at or before the last one seen returns None (replay after a restart never re-sends).
        Missing inputs (None) skip the bar.
        """
        rule = {r.id: r for r in self.rules}[rule_id]
        t = self._tracks.get(rule_id)
        if (t is not None and bar_close <= t.last_bar) or any(
            inputs.get(k) is None for k in rule.inputs
        ):
            return None
        v = rule.value(inputs)
        if t is None:
            s = _next(rule, inputs, v, None)
            self._tracks[rule_id] = _Track(s, s, None, bar_close)
            return None
        t.last_bar = bar_close
        # each daily file is its own event: no band memory, and a second big day fires again
        t.cond = _next(rule, inputs, v, None if rule.eod else t.cond)
        if (t.cond == t.told and not rule.eod) or (
            t.told_at is not None and bar_close - t.told_at < rule.hold
        ):
            return None
        prev, t.told = t.told, t.cond
        if _key(rule, t.cond) not in rule.templates:
            return None
        t.told_at = bar_close
        return Insight(rule.id, bar_close, t.cond, render(rule, t.cond, inputs, bar_close, prev), v)

    def to_json(self) -> str:
        out = {
            k: {
                "cond": t.cond,
                "told": t.told,
                "told_at": None if t.told_at is None else t.told_at.isoformat(),
                "last_bar": t.last_bar.isoformat(),
            }
            for k, t in self._tracks.items()
        }
        return json.dumps(out, sort_keys=True)

    @classmethod
    def from_json(cls, text: str, rules: tuple[Rule, ...] = RULES) -> "InsightBook":
        """State for rules no longer in the table is dropped."""
        raw: object = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("insight state must be a JSON object")
        book = cls(rules=rules)
        ids = {r.id for r in rules}
        for k, v in cast(dict[str, object], raw).items():
            if k not in ids:
                continue
            if not isinstance(v, dict):
                raise ValueError(f"{k}: bad state")
            d = cast(dict[str, object], v)
            told_at = d["told_at"]
            book._tracks[k] = _Track(
                _state(d["cond"]),
                _state(d["told"]),
                None if told_at is None else datetime.fromisoformat(str(told_at)),
                datetime.fromisoformat(str(d["last_bar"])),
            )
        return book


def _state(o: object) -> State:
    if isinstance(o, bool) or not isinstance(o, str | int | float):
        raise ValueError(f"bad state {o!r}")
    return o if isinstance(o, str) else float(o)
