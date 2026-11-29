"""Day-by-day backtest journal, for checking against the chart.

    uv run python journal.py --date 2024-06-12            # every screener hit + trades that day
    uv run python journal.py --date 2024-06-12 --symbol TRENT
    uv run python journal.py --symbol TRENT               # that stock's full history

Reads backtest_signals.csv / backtest_trades.csv (written by backtest.py; also in market.duckdb
as bt_signals / bt_trades). Prices are split/bonus-adjusted, like a TradingView adjusted chart.
"""

import argparse

import pandas as pd

HIT_COLS = ["date", "symbol", "screener", "close", "entry", "stop", "target", "rs_5", "rs_21",
            "rs_rank", "3r_status"]  # fmt: skip
TRADE_COLS = ["symbol", "screener", "mode", "signal", "fill", "entry", "exit_date", "exit", "r",
              "open"]  # fmt: skip


def day(hits: pd.DataFrame, trades: pd.DataFrame, date: str) -> dict[str, pd.DataFrame]:
    live = (trades["fill"] <= date) & (trades["exit_date"] >= date)
    return {
        "screener hits": hits[hits["date"] == date],
        "entered": trades[trades["fill"] == date],
        "exited": trades[trades["exit_date"] == date],
        "holding": trades[live & (trades["fill"] < date) & (trades["exit_date"] > date)],
    }


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--date")
    p.add_argument("--symbol")
    p.add_argument("--mode", default="3r", help="exit mode for trades (3r, trail_long, ...)")
    p.add_argument("--hits", default="backtest_signals.csv")
    p.add_argument("--trades", default="backtest_trades.csv")
    a = p.parse_args(argv)
    hits, trades = pd.read_csv(a.hits), pd.read_csv(a.trades)
    trades = trades[trades["mode"].eq(a.mode)]
    if a.symbol:
        hits, trades = hits[hits["symbol"].eq(a.symbol)], trades[trades["symbol"].eq(a.symbol)]
    pd.set_option("display.width", 220)
    pd.set_option("display.max_rows", 500)
    if not a.date:
        print(f"== {a.symbol} screener hits")
        print(hits[HIT_COLS].round(3).to_string(index=False))
        print(f"\n== {a.symbol} trades ({a.mode})")
        print(trades[TRADE_COLS].round(2).to_string(index=False))
        return
    for name, df in day(hits, trades, a.date).items():
        cols = HIT_COLS if name == "screener hits" else TRADE_COLS
        print(f"\n== {a.date} {name} ({len(df)})")
        if len(df):
            print(df[[c for c in cols if c in df]].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
