"""Multi-bar pattern detection on daily candles (oldest first). Pure, no I/O.

tight_flag: long base (>= ~6 months) -> volume breakout -> move -> tightening flag with volume
dry-up.
Volume profile is a daily-bar approximation of a fixed-range volume profile (FRVP).
"""

import math
from typing import TypedDict, Unpack

import numpy as np
import pandas as pd

# metric name -> value: bool flags, int lengths, float ratios/levels (nan when undetermined)
Metrics = dict[str, float | bool]

FLAG_KEYS = (
    "flag_ok",
    "base_len",
    "base_depth",
    "breakout_vol_x",
    "move_pct",
    "flag_len",
    "flag_depth",
    "flag_above_pivot",
    "tight_5",
    "contracting",
    "flag_vol_ratio",
    "dryup_vol_ratio",
    "flag_pivot",
    "flag_stop",
    "sl_pct",
    "poc_breakout",
    "flag_above_poc",
)
EMPTY: Metrics = {
    k: (
        False if k in ("flag_ok", "flag_above_pivot", "contracting", "flag_above_poc") else math.nan
    )
    for k in FLAG_KEYS
}


class FlagConfig(TypedDict):
    base_min: int
    base_max_depth: float
    breakout_lookback: int
    breakout_vol_x: float
    move_min: float
    flag_min: int
    flag_max: int
    flag_max_depth: float
    tight_max: float
    dryup_max: float
    continuation: bool


class FlagParams(TypedDict, total=False):
    base_min: int
    base_max_depth: float
    breakout_lookback: int
    breakout_vol_x: float
    move_min: float
    flag_min: int
    flag_max: int
    flag_max_depth: float
    tight_max: float
    dryup_max: float
    continuation: bool


DEFAULTS: FlagConfig = {
    "base_min": 126,  # ~6 months of sessions
    "base_max_depth": 0.50,  # base high/low - 1
    "breakout_lookback": 60,  # breakout must be within this many bars before the peak
    "breakout_vol_x": 1.5,  # breakout-day volume vs prior 50-day average
    "move_min": 0.20,  # peak vs base pivot
    "flag_min": 5,
    "flag_max": 30,
    "flag_max_depth": 0.25,  # peak to flag low
    "tight_max": 0.10,  # last-5-session range
    "dryup_max": 0.70,  # flag avg volume vs breakout-leg avg volume
    # True: any flag after a run-up (leg starts at the lowest low in breakout_lookback bars
    # before the peak), no fresh base breakout needed -- continuation flags in leaders
    "continuation": False,
}


def volume_profile(df: pd.DataFrame, bins: int = 24) -> tuple[float, float, float]:
    """Return (poc, value_area_low, value_area_high) using typical price per bar."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    lo, hi = df["low"].min(), df["high"].max()
    if not hi > lo:
        return float(lo), float(lo), float(hi)
    hist, edges = np.histogram(tp, bins=bins, range=(lo, hi), weights=df["volume"])
    i = int(hist.argmax())
    poc = (edges[i] + edges[i + 1]) / 2
    order = np.argsort(hist)[::-1]
    keep: list[np.intp] = []
    total = hist.sum()
    for j in order:  # widen the value area by volume until it holds 70%
        keep.append(j)
        if hist[keep].sum() >= 0.7 * total:
            break
    return float(poc), float(edges[min(keep)]), float(edges[max(keep) + 1])


def tight_flag(df: pd.DataFrame, **params: Unpack[FlagParams]) -> Metrics:
    p: FlagConfig = {**DEFAULTS, **params}
    n = len(df)
    if n < p["base_min"] + p["flag_min"] + 2:
        return dict(EMPTY)
    h, lo, c, v = (df[k].to_numpy(dtype=float) for k in ("high", "low", "close", "volume"))

    # peak = highest high of the recent window; flag = bars after it
    w = p["flag_max"] + 1
    peak = n - w + int(np.argmax(h[-w:]))
    flag_len = n - 1 - peak
    if flag_len < p["flag_min"]:
        return dict(EMPTY)

    base_hi = df["high"].shift(1).rolling(p["base_min"]).max().to_numpy()
    base_lo = df["low"].shift(1).rolling(p["base_min"]).min().to_numpy()
    avg_vol50 = df["volume"].shift(1).rolling(50).mean().to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        is_bo = (c > base_hi) & (base_hi / base_lo - 1 <= p["base_max_depth"])
    if p["continuation"]:
        b0 = max(peak - p["breakout_lookback"], 0)
        b = b0 + int(np.argmin(lo[b0 : peak + 1]))  # swing low that started the leg
        pivot = lo[b]
        if b >= peak:
            return dict(EMPTY)
    else:
        cands = [
            b
            for b in range(max(peak - p["breakout_lookback"], 1), peak + 1)
            if is_bo[b] and not is_bo[b - 1]
        ]
        if not cands:
            return dict(EMPTY)
        b = cands[0]  # earliest cross = the base breakout; later re-crosses are mid-move
        pivot = base_hi[b]

    fh, fl, fv = h[peak + 1 :], lo[peak + 1 :], v[peak + 1 :]
    half = max(len(fh) // 2, 1)
    early_range = fh[:half].max() / fl[:half].min() - 1
    tight_5 = fh[-5:].max() / fl[-5:].min() - 1
    leg_vol = v[b : peak + 1].mean()
    poc, _, _ = volume_profile(df.iloc[b : peak + 1])
    flag_pivot, flag_stop = float(fh[-5:].max()), float(fl[-5:].min())

    m: Metrics = {
        "base_len": p["base_min"],
        "base_depth": float(base_hi[b] / base_lo[b] - 1),
        "breakout_vol_x": float(v[b] / avg_vol50[b]),
        "move_pct": float(h[peak] / pivot - 1),
        "flag_len": flag_len,
        "flag_depth": float(1 - fl.min() / h[peak]),
        "flag_above_pivot": bool(fl.min() > pivot),
        "tight_5": float(tight_5),
        "contracting": bool(tight_5 < early_range),
        "flag_vol_ratio": float(fv.mean() / leg_vol),
        "dryup_vol_ratio": float(fv[-5:].mean() / avg_vol50[-1]),
        "flag_pivot": flag_pivot,
        "flag_stop": flag_stop,
        "sl_pct": float(1 - flag_stop / flag_pivot),
        "poc_breakout": poc,
        "flag_above_poc": bool(fl.min() > poc),
    }
    m["flag_ok"] = bool(
        (p["continuation"] or m["breakout_vol_x"] >= p["breakout_vol_x"])
        and m["move_pct"] >= p["move_min"]
        and m["flag_depth"] <= p["flag_max_depth"]
        and m["tight_5"] <= p["tight_max"]
        and m["contracting"]
        and m["flag_vol_ratio"] <= p["dryup_max"]
        and m["dryup_vol_ratio"] < 1
    )
    return m


class BottomConfig(TypedDict):
    fall_min: float
    thrust_min: float
    thrust_max_bars: int
    thrust_vol_x: float
    peak_window: int
    flag_min: int
    flag_max_depth: float
    give_back_max: float
    tight_max: float
    dryup_max: float


class BottomParams(TypedDict, total=False):
    fall_min: float
    thrust_min: float
    thrust_max_bars: int
    thrust_vol_x: float
    peak_window: int
    flag_min: int
    flag_max_depth: float
    give_back_max: float
    tight_max: float
    dryup_max: float


BOTTOM_DEFAULTS: BottomConfig = {
    "fall_min": 0.30,  # thrust low vs prior 6-month high
    "thrust_min": 0.30,  # peak high vs thrust low
    "thrust_max_bars": 7,  # low -> peak within this many sessions
    "thrust_vol_x": 3.0,  # biggest thrust-day volume vs prior 50-day average
    "peak_window": 30,  # peak must be within the last N sessions
    "flag_min": 3,
    "flag_max_depth": 0.20,  # peak to flag low
    "give_back_max": 0.50,  # share of the thrust retraced by the flag
    "tight_max": 0.12,  # last-5-session range
    "dryup_max": 0.70,  # flag avg volume vs thrust avg volume
}
BOTTOM_KEYS = (
    "bottom_ok", "fall_pct", "thrust_pct", "thrust_bars", "thrust_vol_x", "flag_len", "flag_depth",
    "give_back", "tight_5", "flag_vol_ratio", "flag_pivot", "flag_stop", "sl_pct",
)  # fmt: skip
BOTTOM_EMPTY: Metrics = {k: (False if k == "bottom_ok" else math.nan) for k in BOTTOM_KEYS}


def bottom_flag(df: pd.DataFrame, **params: Unpack[BottomParams]) -> Metrics:
    """Long fall -> sudden high-volume thrust of 30%+ in about a week -> tight flag."""
    p: BottomConfig = {**BOTTOM_DEFAULTS, **params}
    h, lo, c, v = (df[k].to_numpy(float) for k in ("high", "low", "close", "volume"))
    n = len(df)
    if n < 126 + 50 + p["peak_window"]:
        return dict(BOTTOM_EMPTY)
    pk = n - p["peak_window"] - 1 + int(np.argmax(h[-p["peak_window"] - 1 :]))
    flag_len = n - 1 - pk
    a = pk - p["thrust_max_bars"] + 1
    t = a + int(np.argmin(lo[a : pk + 1]))  # thrust low
    if flag_len < p["flag_min"] or t == pk:
        return dict(BOTTOM_EMPTY)
    fall = 1 - lo[t] / h[t - 126 : t].max()
    downtrend = c[t] < c[t - 50 : t].mean()
    thrust = h[pk] / lo[t] - 1
    vol_x = v[t : pk + 1].max() / v[t - 50 : t].mean()
    flag_lo = lo[pk + 1 :].min()
    depth = 1 - flag_lo / h[pk]
    give_back = (h[pk] - flag_lo) / (h[pk] - lo[t])
    tight_5 = h[-5:].max() / lo[-5:].min() - 1
    vol_ratio = v[pk + 1 :].mean() / v[t : pk + 1].mean()
    pivot, stop = float(h[-5:].max()), float(lo[-5:].min())
    ok = (
        fall >= p["fall_min"]
        and downtrend
        and thrust >= p["thrust_min"]
        and vol_x >= p["thrust_vol_x"]
        and depth <= p["flag_max_depth"] and give_back <= p["give_back_max"]
        and tight_5 <= p["tight_max"] and vol_ratio <= p["dryup_max"]
    )  # fmt: skip
    return {
        "bottom_ok": bool(ok), "fall_pct": float(fall), "thrust_pct": float(thrust),
        "thrust_bars": pk - t, "thrust_vol_x": float(vol_x), "flag_len": flag_len,
        "flag_depth": float(depth), "give_back": float(give_back), "tight_5": float(tight_5),
        "flag_vol_ratio": float(vol_ratio), "flag_pivot": pivot, "flag_stop": stop,
        "sl_pct": 1 - stop / pivot,
    }  # fmt: skip
