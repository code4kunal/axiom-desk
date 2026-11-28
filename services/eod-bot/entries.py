"""Manas Arora-style "strong start" entry on the opening-range candle. Pure, no I/O.

Interpretation of public write-ups (no official rulebook): minor gap up, strong first candle on high
relative volume -> buy the break of the opening-range high, stop at the opening-range low (low of
day).
"""

import datetime as dt
from typing import Any, TypedDict, Unpack

import core
import pandas as pd


class StrongStartConfig(TypedDict):
    min_gap: float
    max_gap: float
    rvol_min: float
    max_sl: float
    adr_mult: float
    lookback_days: int


class StrongStartParams(TypedDict, total=False):
    min_gap: float
    max_gap: float
    rvol_min: float
    max_sl: float
    adr_mult: float
    lookback_days: int


DEFAULTS: StrongStartConfig = {
    "min_gap": 0.0,  # open must be above previous close
    "max_gap": 0.03,  # "minor" gap; bigger gaps are EPs, handled by their own screener
    "rvol_min": 1.5,  # first-candle volume vs average first candle of prior days
    "max_sl": 0.03,  # hard cap on opening-range stop (UNVERIFIED vs Manas's own number)
    "adr_mult": 0.5,  # and stop <= this x stock's average daily range, when adr is given
    "lookback_days": 10,
}


def daily_range(bars: pd.DataFrame) -> float:
    """Average (day high / day low - 1) over the prior days in intraday bars."""
    day: pd.Series[dt.date] = bars["date"].dt.date
    g = bars[day < day.iloc[-1]].groupby(day)
    return float((g["high"].max() / g["low"].min() - 1).mean())


def strong_start(
    bars: pd.DataFrame,
    tick: float = 0.05,
    adr: float | None = None,
    **params: Unpack[StrongStartParams],
) -> dict[str, Any]:
    """bars: intraday candles (bar size = opening-range length), columns
    date/open/high/low/close/volume,
    oldest first, covering today plus prior days. Today's first bar is the opening range."""
    p: StrongStartConfig = {**DEFAULTS, **params}
    day: pd.Series[dt.date] = bars["date"].dt.date
    today = day.iloc[-1]
    prior, tb = bars[day < today], bars[day == today]
    if prior.empty or tb.empty:
        return {"ok": False, "reason": "need today and at least one prior day"}
    orb = tb.iloc[0]
    prev_close = float(prior["close"].iloc[-1])
    prior_day: pd.Series[dt.date] = prior["date"].dt.date
    first_bars = prior.groupby(prior_day).head(1)["volume"].tail(p["lookback_days"])
    gap = orb["open"] / prev_close - 1
    rvol = orb["volume"] / first_bars.mean()
    entry = core.round_tick(orb["high"] + tick, tick)
    stop = float(orb["low"])
    out = {
        "gap": float(gap),
        "rvol": float(rvol),
        "entry": entry,
        "stop": stop,
        "sl_pct": 1 - stop / entry,
    }
    cap = p["max_sl"] if adr is None else min(p["max_sl"], p["adr_mult"] * adr)
    checks = [
        (
            p["min_gap"] < gap <= p["max_gap"],
            f"gap {gap:.2%} not in ({p['min_gap']:.0%}, {p['max_gap']:.0%}]",
        ),
        (orb["close"] > orb["open"], "first candle not green"),
        (orb["close"] > prev_close, "first candle closed below previous close"),
        (rvol >= p["rvol_min"], f"first-candle rvol {rvol:.2f} < {p['rvol_min']}"),
        (
            out["sl_pct"] <= cap,
            f"opening-range stop {out['sl_pct']:.2%} > {cap:.2%}",
        ),
    ]
    failed = [why for ok, why in checks if not ok]
    return {**out, "ok": not failed, "reason": "; ".join(failed) or "strong start"}


def retarget(
    entry: float,
    stop: float,
    old_entry: float,
    old_stop: float,
    old_target: float,
    tick: float = 0.05,
) -> float:
    """Keep the setup's original reward:risk multiple when moving to opening-range levels."""
    r_multiple = (old_target - old_entry) / (old_entry - old_stop)
    return core.round_tick(entry + r_multiple * (entry - stop), tick)
