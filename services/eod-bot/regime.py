"""Situational awareness: should we trade, how much, and when to hedge. Pure functions + one runner.

Rules are public practitioner methods, thresholds are our reading of them (UNVERIFIED vs originals):
- Stockbee (Pradeep Bonde) Market Monitor: 4% up/down day counts and their 5/10-day ratios,
  % of stocks above 40-day MA ("T2108"), stocks up/down 25% in a quarter.
- O'Neil/IBD distribution days: index down >= 0.2% on higher volume than the day before; 5+ in 25
sessions.
- Qullamaggie: only press when the index is above a rising 10/20-day EMA.
"""

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import core
import pandas as pd

if TYPE_CHECKING:
    from _typeshed import SupportsKeysAndGetItem

SECTORS = (
    "Nifty Auto", "Nifty Bank", "Nifty PSU Bank", "Nifty Private Bank",
    "Nifty Financial Services", "Nifty Capital Markets", "Nifty IT", "Nifty Pharma",
    "Nifty Hospitals", "Nifty FMCG", "Nifty Metal", "Nifty Energy", "Nifty Oil & Gas",
    "Nifty Power", "Nifty Realty", "Nifty Media", "Nifty Capital Goods", "Nifty Chemicals",
    "Nifty Consumer Durables", "Nifty India Defence", "Nifty PSE", "Nifty Cement",
    "Nifty Telecommunications", "Nifty India Railways PSU", "Nifty Midcap Select",
    "Nifty Smallcap 250", "Nifty Healthcare Index", "Nifty Consumer Services",
    "Nifty Construction", "Nifty Services Sector",
)  # fmt: skip

# NSE industry (constituent files) -> our sector index, minus the "Nifty " prefix
INDUSTRY_SECTOR = {
    "Capital Goods": "Capital Goods", "Financial Services": "Financial Services",
    "Healthcare": "Healthcare Index", "Automobile and Auto Components": "Auto",
    "Chemicals": "Chemicals", "Fast Moving Consumer Goods": "FMCG",
    "Consumer Services": "Consumer Services", "Information Technology": "IT",
    "Consumer Durables": "Consumer Durables", "Metals & Mining": "Metal",
    "Services": "Services Sector", "Construction": "Construction", "Power": "Power",
    "Utilities": "Power", "Realty": "Realty", "Oil Gas & Consumable Fuels": "Oil & Gas",
    "Telecommunication": "Telecommunications", "Construction Materials": "Cement",
    "Media Entertainment & Publication": "Media",
}  # fmt: skip


def tag_setups(
    rows: "Iterable[SupportsKeysAndGetItem[str, Any]]",
    industry: Mapping[str, str],
    sec: pd.DataFrame,
) -> pd.DataFrame:
    """rows: watchlist setups (symbol, screener, ...). Adds industry, sector index and its
    quadrant."""
    q = sec.set_index("sector")["quadrant"]
    out = pd.DataFrame([dict(r) for r in rows])
    out["industry"] = out["symbol"].map(industry).fillna("Unclassified")
    out["sector"] = out["industry"].map(INDUSTRY_SECTOR)
    out["quadrant"] = out["sector"].map(q).fillna("n/a")
    return out


def breadth(close: pd.DataFrame) -> pd.DataFrame:
    """close: wide frame, index = date, one column per stock."""
    chg = close / close.shift(1) - 1
    valid = close.notna().sum(axis=1)
    up4, dn4 = (chg >= 0.04).sum(axis=1), (chg <= -0.04).sum(axis=1)
    q = close / close.shift(65) - 1
    out = pd.DataFrame({
        "up4": up4, "dn4": dn4,
        "ratio5": up4.rolling(5).sum() / dn4.rolling(5).sum().clip(lower=1),
        "ratio10": up4.rolling(10).sum() / dn4.rolling(10).sum().clip(lower=1),
        "t2108": 100 * (close > close.rolling(40).mean()).sum(axis=1) / valid,
        "up25q": (q >= 0.25).sum(axis=1), "dn25q": (q <= -0.25).sum(axis=1),
    })  # fmt: skip
    return out


def distribution_days(ix: pd.DataFrame, window: int = 25) -> "pd.Series[float]":
    chg = ix["close"] / ix["close"].shift(1) - 1
    dd = (chg <= -0.002) & (ix["volume"] > ix["volume"].shift(1))
    return dd.rolling(window).sum()


def ladder(score: int) -> tuple[float, str]:
    """(exposure fraction, stance) for a 0-6 score."""
    return (
        (1.0, "PRESS: full size, take every A setup") if score == 6
        else (0.6, "NORMAL: standard size, best setups only") if score >= 4
        else (0.25, "LIGHT: quarter size, only the tightest flags") if score >= 2
        else (0.0, "CASH: no new longs")
    )  # fmt: skip


def assess(ix: pd.DataFrame, br: pd.DataFrame, vix: pd.DataFrame) -> dict[str, Any]:
    """ix: Nifty OHLCV (oldest first), br: breadth(), vix: India VIX closes. Uses the last row
    of each."""
    t = core.add_indicators(ix)
    r, b = t.iloc[-1], br.iloc[-1]
    dd = int(distribution_days(ix).iloc[-1])
    vix_now, vix_5 = float(vix["close"].iloc[-1]), float(vix["close"].iloc[-6])
    checks = {
        "Nifty above rising 20-EMA": bool(r["close"] > r["ema_20"]
                                          and r["ema_20"] > t["ema_20"].iloc[-6]),
        "Nifty above 50-SMA": bool(r["close"] > r["sma_50"]),
        "10-day 4% breadth ratio >= 1": bool(b["ratio10"] >= 1),
        "T2108 >= 40%": bool(b["t2108"] >= 40),
        "more stocks +25% than -25% in a quarter": bool(b["up25q"] > b["dn25q"]),
        "fewer than 5 distribution days (25 sessions)": dd < 5,
    }  # fmt: skip
    score = sum(checks.values())
    exposure, stance = ladder(score)
    hedge = (r["close"] < r["sma_50"] and dd >= 5) or (
        vix_now > 1.2 * vix_5 and r["close"] < r["ema_20"]
    )
    bottom_watch = b["t2108"] < 20 or (b["up4"] >= 3 * max(b["dn4"], 1) and b["t2108"] < 40)
    return {
        "score": score, "exposure": exposure, "stance": stance, "checks": checks,
        "hedge": bool(hedge), "bottom_watch": bool(bottom_watch), "dist_days": dd,
        "nifty": float(r["close"]), "nifty_rsi": float(r["rsi_14"]),
        "nifty_rvol": float(r["rvol"]), "vix": vix_now, "vix_5d_chg": vix_now / vix_5 - 1,
        **{k: float(b[k]) for k in br.columns},
    }  # fmt: skip


def sectors(idx: pd.DataFrame, bench: str = "Nifty 50") -> pd.DataFrame:
    """idx: long frame date/name/OHLCV/pe/pb. Relative strength vs bench, RSI, RVOL, valuation
    vs own mean."""
    base = idx[idx["name"] == bench].set_index("date")["close"]
    rows: list[dict[str, Any]] = []
    for name, g in idx[idx["name"].isin(SECTORS)].groupby("name"):
        g = g.sort_values("date").reset_index(drop=True)
        t = core.add_indicators(g).iloc[-1]
        b = base.reindex(g["date"]).to_numpy()
        rs_1m = t["ret_21"] - (b[-1] / b[-22] - 1)
        rs_3m = t["ret_63"] - (b[-1] / b[-64] - 1)
        rows.append({
            "sector": str(name).replace("Nifty ", ""), "ret_1m": t["ret_21"], "rs_1m": rs_1m,
            "rs_3m": rs_3m,
            "rsi": t["rsi_14"], "rvol": t["rvol"], "above_50": bool(t["close"] > t["sma_50"]),
            "pe": g["pe"].iloc[-1], "pe_vs_mean": g["pe"].iloc[-1] / g["pe"].mean() - 1,
            "pb_vs_mean": g["pb"].iloc[-1] / g["pb"].mean() - 1,
            "quadrant": ("LEADING" if rs_3m > 0 and rs_1m > 0 else "WEAKENING" if rs_3m > 0
                         else "IMPROVING" if rs_1m > 0 else "LAGGING"),
        })  # fmt: skip
    return pd.DataFrame(rows).sort_values("rs_1m", ascending=False)


def run() -> tuple[dict[str, Any], pd.DataFrame, dict[str, str]]:
    """Load stored NSE data, print the desk briefing."""
    import nse_eod

    con = nse_eod.connect()
    nse_eod.sync_indices(con)
    data = nse_eod.load(con)
    close = pd.DataFrame({s: g.set_index("date")["close"] for s, g in data.items()}).sort_index()
    idx = con.execute("select * from idx order by date").df()
    a = assess(nse_eod.load_index(con), breadth(close), nse_eod.load_index(con, "India VIX"))
    return a, sectors(idx), nse_eod.sync_sectors(con)


def setups_by_sector(tags: pd.DataFrame) -> str:
    lines = ["SETUPS BY SECTOR (trade leaders first, size down laggards)"]
    order = {"LEADING": 0, "IMPROVING": 1, "WEAKENING": 2, "LAGGING": 3, "n/a": 4}
    for q, g in sorted(tags.groupby("quadrant"), key=lambda x: order[str(x[0])]):
        lines.append(
            f"[{q}] "
            + ", ".join(f"{r.symbol} ({r.industry}; {r.screener})" for r in g.itertuples())
        )
    return "\n".join(lines)


def briefing(a: Mapping[str, Any], sec: pd.DataFrame) -> str:
    lines = [
        f"MARKET {a['score']}/6 -> {a['stance']} (exposure {a['exposure']:.0%})",
        f"Nifty {a['nifty']:.0f}  RSI {a['nifty_rsi']:.0f}  RVOL {a['nifty_rvol']:.2f}  "
        f"VIX {a['vix']:.1f} "
        f"({a['vix_5d_chg']:+.0%} 5d)  dist days {a['dist_days']}",
        f"Breadth: 4% up/down {a['up4']:.0f}/{a['dn4']:.0f}  ratio5 {a['ratio5']:.2f}  "
        f"ratio10 {a['ratio10']:.2f}  "
        f"T2108 {a['t2108']:.0f}%  +25%q/-25%q {a['up25q']:.0f}/{a['dn25q']:.0f}",
        *[f"  {'ok ' if v else 'NO '} {k}" for k, v in a["checks"].items()],
    ]
    if a["hedge"]:
        lines.append(
            "HEDGE: index below 50-SMA with distribution, or VIX spiking -> "
            "cut longs / buy Nifty put spread"
        )
    if a["bottom_watch"]:
        lines.append("BOTTOM WATCH: breadth washed out or thrusting -> look for bottoming flags")
    for q in ("LEADING", "IMPROVING", "WEAKENING"):
        s = sec[sec["quadrant"] == q]
        if len(s):
            lines.append(
                f"{q}: "
                + ", ".join(
                    f"{r.sector} (RS1m {r.rs_1m:+.1%}, RSI {r.rsi:.0f})" for r in s.itertuples()
                )
            )
    return "\n".join(lines)
