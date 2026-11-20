"""Hard-risk guards and alert de-duplication (U8, U11; R242, R250). Not backtested; labelled so.

An alert is keyed by (guard, scope). It notifies when it opens, when the breach worsens by the
escalation factor since the last notice, and when it clears. Nothing repeats while it holds.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Limits:
    max_loss: float  # rupees, positive number
    max_abs_delta: float  # underlying units per underlying
    max_abs_gamma: float
    escalation: float = 1.5


@dataclass(frozen=True, slots=True)
class Breach:
    guard: str
    scope: str
    value: float
    limit: float
    text: str


@dataclass(frozen=True, slots=True)
class Alert:
    kind: str  # "opened", "escalated", "cleared"
    guard: str
    scope: str
    text: str


def check(
    scope: str,
    pnl: float,
    delta: float,
    gamma: float,
    vega: float,
    vrp: float | None,
    blind_legs: tuple[str, ...],
    limits: Limits,
) -> list[Breach]:
    out: list[Breach] = []
    if pnl < -limits.max_loss:
        out.append(
            Breach(
                "max_loss",
                scope,
                -pnl,
                limits.max_loss,
                f"{scope}: loss Rs {-pnl:,.0f} past limit Rs {limits.max_loss:,.0f}",
            )
        )
    if abs(delta) > limits.max_abs_delta:
        out.append(
            Breach(
                "delta",
                scope,
                abs(delta),
                limits.max_abs_delta,
                f"{scope}: book delta {delta:+,.0f} past ±{limits.max_abs_delta:,.0f}",
            )
        )
    if abs(gamma) > limits.max_abs_gamma:
        out.append(
            Breach(
                "gamma",
                scope,
                abs(gamma),
                limits.max_abs_gamma,
                f"{scope}: book gamma {gamma:+,.2f} past ±{limits.max_abs_gamma:,.2f}",
            )
        )
    if vrp is not None and vega < 0 and vrp < 0:
        out.append(
            Breach(
                "vrp_negative",
                scope,
                -vrp,
                0.0,
                f"{scope}: short vega while VRP is {vrp * 100:+.1f} vol pts (IV below RV)",
            )
        )
    if blind_legs:
        out.append(
            Breach(
                "guard_blind",
                scope,
                float(len(blind_legs)),
                0.0,
                f"{scope}: surface unavailable for {', '.join(blind_legs)}; greeks are broker's",
            )
        )
    return out


@dataclass
class AlertBook:
    escalation: float = 1.5
    _active: dict[tuple[str, str], float] = field(default_factory=dict[tuple[str, str], float])

    def update(self, breaches: list[Breach], scopes_checked: set[str]) -> list[Alert]:
        """Alerts for transitions only.

        A breach absent this tick clears only if its scope was checked this tick.
        """
        alerts: list[Alert] = []
        now = {(b.guard, b.scope): b for b in breaches}
        for key, b in now.items():
            last = self._active.get(key)
            if last is None:
                alerts.append(Alert("opened", b.guard, b.scope, "NOT BACKTESTED GUARD: " + b.text))
                self._active[key] = b.value
            elif b.value >= last * self.escalation and b.value > last:
                alerts.append(Alert("escalated", b.guard, b.scope, "WORSE: " + b.text))
                self._active[key] = b.value
        for key in [k for k in self._active if k not in now and k[1] in scopes_checked]:
            del self._active[key]
            alerts.append(Alert("cleared", key[0], key[1], f"Cleared: {key[0]} on {key[1]}"))
        return alerts

    def active(self) -> list[tuple[str, str]]:
        return sorted(self._active)
