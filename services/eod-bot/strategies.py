"""Pre-registered strategy books vs Nifty: the only scoreboard that matters.

    uv run python strategies.py

Each book = exit mode + screeners + optional market-timing switch + optional top-N per day.
Books were fixed on 2026-11-28 BEFORE this run; do not add books after seeing results without
saying so. Train = signals before SPLIT, test = from SPLIT. CAGR from learn.portfolio (1% risk per
trade, position <= 1/slots of equity).
"""

import argparse
from pathlib import Path
from typing import NotRequired, TypedDict

import duckdb
import learn
import pandas as pd
import ranker

SPLIT = "2025-05-01"
EP = ("qm_episodic_pivot", "qm_ep_wide")
NIFTY = str(Path(__file__).parent / "ui" / "nifty.parquet")


class Strategy(TypedDict):
    mode: str
    screeners: NotRequired[tuple[str, ...]]  # default: all
    timing: NotRequired[bool]
    top: NotRequired[int]  # max new signals per day
    rs_min: NotRequired[float]


BOOKS: dict[str, Strategy] = {
    "A all signals, 3R (baseline)": {"mode": "3r"},
    "B EP, confirm+partial": {"mode": "confirm_partial", "screeners": EP},
    "C EP, confirm+partial, timing": {"mode": "confirm_partial", "screeners": EP, "timing": True},
    "D all, confirm+partial, timing, top2": {"mode": "confirm_partial", "timing": True, "top": 2},
    "E all, partial, timing, top2": {"mode": "partial", "timing": True, "top": 2},
    "F all, confirm 3R, timing, top2": {"mode": "confirm", "timing": True, "top": 2},
    "G RS>=90, trail 1y, timing, top2": {
        "mode": "trail_long", "timing": True, "top": 2, "rs_min": 0.9},
}  # fmt: skip


def timing_ok(t: pd.DataFrame) -> "pd.Series[bool]":
    """Market switch at the signal close: Nifty above its 50-day average, its 20-day average
    higher than 5 sessions earlier, and >= 40% of stocks above their 40-day average (T2108)."""
    return t["nifty_ext50"].gt(0) & t["nifty_sma20_up"].eq(1) & t["t2108"].ge(40)


def top_n(t: pd.DataFrame, n: int) -> pd.DataFrame:
    """At most n new symbols per signal day: most screeners agreeing first, then mean RS
    percentile (5d, 21d, 63d). One trade per symbol per day even if several screeners fired."""
    rs = t[["rs_5", "rs_21", "rs_rank"]].mean(axis=1)
    t = t.assign(_rs=rs).sort_values(
        ["signal", "confluence", "_rs"], ascending=[True, False, False]
    )
    t = t.drop_duplicates(["signal", "symbol"])
    return t.groupby("signal", sort=False).head(n).drop(columns="_rs")


def select(trades: pd.DataFrame, book: Strategy) -> pd.DataFrame:
    t = trades[trades["mode"].eq(book["mode"])]
    if "screeners" in book:
        t = t[t["screener"].isin(book["screeners"])]
    if "rs_min" in book:
        t = t[t["rs_rank"].ge(book["rs_min"])]
    if book.get("timing"):
        t = t[timing_ok(t)]
    t = t.drop_duplicates(["signal", "symbol"])  # several screeners, one position
    return top_n(t, book["top"]) if "top" in book else t


def nifty_cagr(start: str, end: str, path: str = NIFTY) -> float:
    q = f"select date, close from '{path}' where date between ? and ? order by date"
    n = duckdb.connect().execute(q, [start, end]).df()
    return float(learn.cagr(n["close"].iloc[-1] / n["close"].iloc[0], start, end))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--trades", default="backtest_trades.csv")
    p.add_argument("--hits", default="backtest_signals.csv")
    a = p.parse_args(argv)
    raw = pd.read_csv(a.trades)
    raw = raw.assign(confluence=ranker.confluence(pd.read_csv(a.hits), raw))
    t = raw.assign(net_r=learn.net_r)  # open trades included, marked at the last close
    lo, hi = str(t["fill"].min()), str(t["exit_date"].max())
    windows = (("full", lo, hi), ("train", lo, SPLIT), ("test", SPLIT, hi))
    bench = {w: 100 * nifty_cagr(s, e) for w, s, e in windows}
    print("Nifty 50 CAGR  " + "  ".join(f"{w} {v:+6.1f}%" for w, v in bench.items()))
    print(f"pass = test CAGR >= 2x Nifty test ({2 * bench['test']:+.1f}%)\n")
    for name, book in BOOKS.items():
        g = select(t, book)
        for slots in (5, 10):
            cells: list[float] = []
            dd = 0.0
            for _, s, e in windows:
                part = g[(g["signal"] >= s) & (g["signal"] < e)] if s != lo or e != hi else g
                bk = learn.portfolio(part, slots=slots)
                cells.append(100 * learn.cagr(bk["equity"], s, e))
                dd = max(dd, bk["max_dd"])
            ok = "PASS" if cells[2] >= 2 * bench["test"] else "fail"
            print(f"{name:38} slots {slots:2}  n {len(g):5}  mean {g['net_r'].mean():+.2f}R  "
                  f"CAGR full {cells[0]:+6.1f}% train {cells[1]:+6.1f}% test {cells[2]:+6.1f}%  "
                  f"maxDD {100 * dd:4.1f}%  {ok}")  # fmt: skip
        yr = g.groupby(g["fill"].str[:4])["net_r"].agg(["size", "mean"]).round(2)
        print(f"{'':38} by year: " + "  ".join(
            f"{y} n{int(r['size'])} {r['mean']:+.2f}R" for y, r in yr.iterrows()))  # fmt: skip


if __name__ == "__main__":
    main()
