"""Walk-forward setup ranker: learn which setups to take from the trailing year's outcomes.

Each quarter: fit a ridge regression of net R on rank-transformed setup features using only
trades CLOSED before the quarter; next quarter, take a setup only if its predicted R is in the
top TOP of the training predictions and above zero. Pre-registered: LAMBDA_PER_TRADE, TOP,
features. Features measured after the fill (fill_clv, fill_vol_x) are excluded: lookahead.
"""

import argparse
import itertools
from typing import Any

import learn
import numpy as np
import numpy.typing as npt
import pandas as pd

FEATURES = (
    "rs_rank", "rs_21", "rs_5", "ret_63", "adr_20", "rvol", "rsi_14", "atr_ext_50", "move_pct",
    "flag_depth",
    "tight_5", "flag_vol_ratio", "dryup_vol_ratio", "breakout_vol_x", "base_depth", "score",
    "exposure", "t2108", "ratio10", "t2108_5d", "nifty_ext50", "sl_pct",
    "confluence",
)  # fmt: skip
CONFLUENCE_DAYS = 14  # calendar days: ~10 sessions
LAMBDA_PER_TRADE = 1.0  # ridge penalty = this x n_train: heavy shrinkage for ~100-trade years
TOP = 0.3  # take setups predicted in the top 30% of the training distribution
MIN_TRAIN = 40
Floats = npt.NDArray[np.float64]


def rs(close: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Return percentile vs all stocks over 3 months (rs_rank), 1 month, 1 week.
    close: wide frame, index = date, one column per stock."""
    return {k: (close / close.shift(n) - 1).rank(axis=1, pct=True)
            for k, n in (("rs_rank", 63), ("rs_21", 21), ("rs_5", 5))}  # fmt: skip


def confluence(hits: pd.DataFrame, trades: pd.DataFrame) -> "pd.Series[float]":
    """Distinct screeners that matched the symbol (filled or not: whether a signal fills is
    decided after it) in the CONFLUENCE_DAYS up to and including each trade's signal date."""
    sig = hits[["symbol", "screener", "date"]].drop_duplicates()
    sig = sig.assign(d=pd.to_datetime(sig["date"]))
    out: dict[tuple[str, str], float] = {}
    for sym, g in sig.groupby("symbol"):
        d, sc = g["d"].to_numpy(), g["screener"].to_numpy()
        for day in np.unique(d):
            m = (d <= day) & (d > day - np.timedelta64(CONFLUENCE_DAYS, "D"))
            out[(str(sym), str(pd.Timestamp(day).date()))] = float(len(set(sc[m])))
    keys = zip(trades["symbol"].astype(str), trades["signal"].astype(str), strict=True)
    return pd.Series([out.get(k, 1.0) for k in keys], index=trades.index, dtype=float)


def ranks(train: "pd.Series[float]", x: "pd.Series[float]") -> Floats:
    """Percentile of x within train's distribution, centred on 0; missing -> 0 (the median)."""
    ref = np.sort(train.dropna().to_numpy(float))
    if len(ref) == 0:
        return np.zeros(len(x))
    p: Floats = np.searchsorted(ref, x.to_numpy(float), side="right") / len(ref) - 0.5
    return np.where(x.isna().to_numpy(), 0.0, p).astype(np.float64)


def design(train: pd.DataFrame, x: pd.DataFrame, screeners: list[str]) -> Floats:
    cols = [ranks(train[f], x[f]) for f in FEATURES if f in x]
    cols += [
        x["screener"].eq(s).to_numpy(float) - train["screener"].eq(s).mean() for s in screeners
    ]
    return np.column_stack(cols).astype(np.float64)


class Model:
    def __init__(self, train: pd.DataFrame) -> None:
        self.train = train
        self.screeners = sorted(train["screener"].unique())
        x = design(train, train, self.screeners)
        y = train["net_r"].to_numpy(float)
        self.mean = float(y.mean())
        lam = LAMBDA_PER_TRADE * len(y)
        self.w: Floats = np.linalg.solve(x.T @ x + lam * np.eye(x.shape[1]), x.T @ (y - self.mean))
        self.cut = float(np.quantile(self.predict(train), 1 - TOP))

    def predict(self, x: pd.DataFrame) -> Floats:
        return self.mean + design(self.train, x, self.screeners) @ self.w

    def take(self, x: pd.DataFrame) -> npt.NDArray[np.bool_]:
        p = self.predict(x)
        return (p >= self.cut) & (p > 0)

    def weights(self) -> dict[str, float]:
        names = [f for f in FEATURES if f in self.train] + [f"is_{s}" for s in self.screeners]
        return dict(zip(names, self.w.round(3).tolist(), strict=True))


def walk_forward(trades: pd.DataFrame, start: str, mode: str = "3r") -> pd.DataFrame:
    """Out-of-sample setups (taken or not) with the quarter's decision in column `taken`."""
    t = trades[trades["mode"].eq(mode) & ~trades["open"].astype(bool)].assign(net_r=learn.net_r)
    t = t.assign(sig=pd.to_datetime(t["signal"]), done=pd.to_datetime(t["exit_date"]))
    edges = pd.date_range(start, t["sig"].max() + pd.DateOffset(months=3), freq="QS")
    out: list[pd.DataFrame] = []
    for a, b in itertools.pairwise(edges):
        train = t[(t["sig"] >= a - pd.Timedelta(days=learn.LOOKBACK_DAYS)) & (t["done"] < a)]
        test = t[(t["sig"] >= a) & (t["sig"] < b)]
        if test.empty:
            continue
        if len(train) < MIN_TRAIN:
            out.append(test.assign(quarter=a.date().isoformat(), taken=False))
            continue
        m = Model(train)
        out.append(test.assign(quarter=a.date().isoformat(), taken=m.take(test)))
    return pd.concat(out, ignore_index=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--trades", default="backtest_trades.csv")
    p.add_argument("--hits", default="backtest_signals.csv")
    p.add_argument("--start", default="2024-10-01")
    a = p.parse_args(argv)
    trades = pd.read_csv(a.trades)
    trades = trades.assign(confluence=confluence(pd.read_csv(a.hits), trades))
    c = trades[trades["mode"].eq("3r") & ~trades["open"].astype(bool)].assign(net_r=learn.net_r)
    print("== confluence (distinct screeners on the symbol within 14 days), 3r, all years")
    for k, g in c.groupby(c["confluence"].clip(upper=3)):
        print(f"  {int(k)}{'+' if k >= 3 else ' '} screeners  {learn.summary(g['net_r'])}")
    for mode in ("3r", "be", "trail_long"):
        wf = walk_forward(trades, a.start, mode)
        took, rest = wf[wf["taken"]], wf[~wf["taken"]]
        rs90 = wf[wf["rs_rank"].ge(0.9)]
        print(f"\n== {mode}: out of sample from {a.start}")
        for name, g in (("ranker takes", took), ("ranker rejects", rest),
                        ("static RS>=90", rs90), ("every setup", wf)):  # fmt: skip
            print(f"  {name:16} {learn.summary(g['net_r'])}")
        q = wf.groupby("quarter").apply(lambda g: pd.Series({
            "setups": len(g), "taken": int(g["taken"].sum()),
            "took_R": g.loc[g["taken"], "net_r"].mean(), "all_R": g["net_r"].mean()}))  # fmt: skip
        print(q.round(2).to_string())
        lo, hi = str(took["fill"].min()), str(took["exit_date"].max())
        for slots in (5, 10):
            bk = learn.portfolio(took, slots=slots)
            g = 100 * learn.cagr(bk["equity"], lo, hi)
            print(f"  ranker portfolio slots {slots:2}: CAGR {g:+.1f}%  trades {bk['trades']}"
                  f"  maxDD {100 * bk['max_dd']:.1f}%")  # fmt: skip
    t = trades[trades["mode"].eq("3r") & ~trades["open"].astype(bool)].assign(net_r=learn.net_r)
    recent = t[pd.to_datetime(t["exit_date"]) >= pd.Timestamp.now() - pd.Timedelta(days=365)]
    w: dict[str, Any] = Model(recent).weights()
    print(
        "\nlatest model weights (3r, trailing year):",
        dict(sorted(w.items(), key=lambda kv: -abs(kv[1]))[:8]),
    )


if __name__ == "__main__":
    main()
