"""Pure logic: indicators, rule evaluation, levels, alert state machine. No I/O."""

import math
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from typing import Any, TypedDict, cast

import pandas as pd
import patterns

SAFE_FUNCS: dict[str, Callable[..., Any]] = {"min": min, "max": max, "abs": abs, "round": round}


class Setup(TypedDict):
    screener: str
    side: str
    entry: float
    stop: float
    target: float


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """df: daily candles with open/high/low/close/volume, oldest first."""
    d = df.copy()
    c = d["close"]
    for n in (7, 20, 50, 65, 150, 200):
        d[f"sma_{n}"] = c.rolling(n).mean()
    for n in (21, 63, 126):  # ~1, 3, 6 months
        d[f"ret_{n}"] = c / c.shift(n) - 1
    d["adr_20"] = (d["high"] / d["low"]).rolling(20).mean() - 1
    d["turnover_20"] = (c * d["volume"]).rolling(20).mean()
    for k in ("open", "high", "low", "close", "volume"):
        d[f"prev_{k}"] = d[k].shift(1)
    d["ti65"] = d["sma_7"] / d["sma_65"]  # Stockbee trend intensity
    d["gap"] = d["open"] / d["prev_close"] - 1
    d["range_5"] = d["high"].rolling(5).max() / d["low"].rolling(5).min() - 1
    d["rvol"] = d["volume"] / d["volume"].shift(1).rolling(20).mean()
    for n in (9, 20, 50):
        d[f"ema_{n}"] = c.ewm(span=n, adjust=False).mean()
    # prior-session windows exclude today, so "close > hh_20" means a real breakout
    d["hh_20"] = d["high"].shift(1).rolling(20).max()
    d["ll_20"] = d["low"].shift(1).rolling(20).min()
    d["avg_vol_20"] = d["volume"].shift(1).rolling(20).mean()
    delta = c.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d["rsi_14"] = 100 - 100 / (1 + up / dn)
    prev = c.shift(1)
    tr = pd.concat(
        [d["high"] - d["low"], (d["high"] - prev).abs(), (d["low"] - prev).abs()],
        axis=1,
    ).max(axis=1)
    d["atr_14"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d["atr_ext_50"] = (c - d["sma_50"]) / d["atr_14"]  # Jeff Sun-style extension from the 50-MA
    return d


def evaluate(expr: str, ns: Mapping[str, Any]) -> Any:
    """Evaluate a config expression with no builtins; only indicator names + SAFE_FUNCS."""
    return eval(compile(expr, "<rule>", "eval"), {"__builtins__": {}}, {**SAFE_FUNCS, **ns})


def _round_tick(x: float, tick: float) -> float:
    exponent = Decimal(str(tick)).normalize().as_tuple().exponent
    if isinstance(exponent, str):  # NaN/inf tick: old code raised TypeError on unary minus too
        raise TypeError(f"tick must be finite, got {tick!r}")
    decimals = max(0, -exponent)  # 0.05->2, 0.00001->5
    return round(round(x / tick) * tick, decimals)


round_tick = _round_tick  # public alias so other modules need not reach into a private name


def namespace(df: pd.DataFrame, screener: Mapping[str, Any]) -> dict[str, Any]:
    """Every name a rule can use for the latest candle: indicators + pattern metrics."""
    # cast: column labels are always str here; pandas-stubs types to_dict() keys as Hashable
    row = cast(dict[str, Any], add_indicators(df).iloc[-1].to_dict())
    pattern = getattr(patterns, screener.get("pattern", "tight_flag"))
    row.update(pattern(df, **screener.get("params", {})))
    return row


def screen_one(df: pd.DataFrame, screener: Mapping[str, Any], tick: float = 0.05) -> Setup | None:
    """Return a setup dict if the latest candle matches the screener, else None."""
    if df.empty:
        return None
    row = namespace(df, screener)
    try:
        matched = evaluate(screener["when"], row)
    except NameError as e:
        raise ValueError(f"screener {screener['name']}: unknown name in 'when': {e}") from e
    if not matched:  # NaN comparisons are False, so short histories never match
        return None
    ns = dict(row)
    levels: dict[str, float] = {}
    for key in ("entry", "stop", "target"):
        v = float(evaluate(screener[key], ns))
        if math.isnan(v):
            return None
        levels[key] = ns[key] = _round_tick(v, tick)
    side = screener.get("side", "long")
    e, s, t = levels["entry"], levels["stop"], levels["target"]
    if (side == "long" and not s < e < t) or (side == "short" and not t < e < s):
        return None  # inconsistent levels; never alert on them
    return Setup(screener=screener["name"], side=side, entry=e, stop=s, target=t)


def step(
    status: str, side: str, entry: float, stop: float, target: float, ltp: float
) -> tuple[str, str | None]:
    """Alert state machine. Returns (new_status, event or None).

    pending -> triggered (entry crossed) -> target | stopped. Terminal states emit nothing.
    """
    sign = 1 if side == "long" else -1
    if status == "pending" and sign * (ltp - entry) >= 0:
        return "triggered", "ENTRY"
    if status == "triggered":
        if sign * (ltp - target) >= 0:
            return "target", "TARGET"
        if sign * (ltp - stop) <= 0:
            return "stopped", "STOP"
    return status, None


def advance(rows: Iterable[dict[str, Any]], price: float) -> list[tuple[dict[str, Any], str]]:
    """Run step() for every setup row of one symbol; mutate status, return [(row, event)]."""
    fired: list[tuple[dict[str, Any], str]] = []
    for r in rows:
        new, event = step(r["status"], r["side"], r["entry"], r["stop"], r["target"], price)
        if event:
            r["status"] = new
            fired.append((r, event))
    return fired
