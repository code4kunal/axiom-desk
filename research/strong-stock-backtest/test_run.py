"""Portfolio accounting and metric checks on tiny synthetic frames (no network)."""

import numpy as np
import pandas as pd
import run


def test_dd_duration_starts_at_last_session_at_the_peak():
    idx = pd.bdate_range("2016-01-04", periods=7)
    eq = pd.Series([100, 100, 100, 90, 95, 100, 101.0], index=idx)
    d = run.dd_stats(eq)
    assert d["dd_peak"] == str(idx[2].date())
    assert d["dd_recovered"] == str(idx[5].date())
    assert d["dd_duration_sessions"] == 4


def _panel(closes):
    idx = pd.bdate_range("2016-01-04", periods=len(closes))
    c = pd.DataFrame({"X": closes, "Y": closes}, index=idx, dtype=float)
    return idx, {"c": c}


def _cand(ticker, idx, exits):
    return {
        "ticker": ticker,
        "sector": "S" + ticker,
        "signal_date": idx[0],
        "entry_date": idx[1],
        "entry": 100.0,
        "stop": 90.0,
        "tp1": 110.0,
        "tp2": 120.0,
        "rr": 1.0,
        "rs_rank": 0.9,
        "sector_rank": 1.0,
        "regime_ok": True,
        "sig20": 0.0,
        "adv20": 1e9,
        "exits": exits,
    }


FREE = {"slip": 0.0, "fees": lambda side, value: 0.0}


def test_simulate_books_closed_trade_and_leaves_end_of_data_position_open():
    idx, P = _panel([100, 100, 105, 110, 95, 112, 115, 118])
    stopped = _cand("X", idx, [(idx[4], 1.0, 90.0, "stop")])
    still_open = _cand(
        "Y", idx, [(idx[3], 0.4, 110.0, "tp1"), (idx[-1], 0.6, 118.0, "open_at_end")]
    )
    eq, inv, tr, _ = run.simulate(P, pd.DataFrame([stopped, still_open]), FREE)
    qty = np.floor(run.CAPITAL * 0.005 / (10 + 0.1))  # risk cap binds: 4950
    x = tr[tr["ticker"] == "X"].iloc[0]
    assert x["qty"] == qty and x["exit_reason"] == "stop"
    assert abs(x["pnl"] - qty * (90 - 100)) < 1e-6
    y = tr[tr["ticker"] == "Y"].iloc[0]
    assert y["exit_reason"] == "open_mark"  # still held on the last session, not a closed trade
    stats = run.trade_stats(tr)
    assert stats["trades"] == 1 and stats["still_open_at_end"] == 1
    q1 = np.round(0.4 * qty)
    expect = run.CAPITAL + qty * (90 - 100) + q1 * (110 - 100) + (qty - q1) * (118 - 100)
    assert abs(eq.iloc[-1] - expect) < 1e-6
    assert inv.iloc[-1] == (qty - q1) * 118
