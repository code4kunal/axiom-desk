from datetime import date, datetime

import live
import numpy as np
import pandas as pd
import pytest

NOW = datetime(2026, 11, 20, 15, 20, tzinfo=live.IST)  # a Friday
TODAY = pd.Timestamp("2026-11-20")


def test_parse_quotes_reads_dhan_quote_shape():
    resp = {
        "status": "success",
        "data": {
            "NSE_EQ": {
                "11536": {
                    "last_price": 4525.55,
                    "last_trade_time": "20/11/2026 15:19:58",
                    "volume": 120000,
                    "ohlc": {"open": 4521.45, "close": 4507.85, "high": 4530, "low": 4500},
                }
            }
        },
    }
    q = live.parse_quotes(resp)
    assert q == {
        11536: dict(o=4521.45, h=4530, l=4500, c=4525.55, v=120000, ltt="20/11/2026 15:19:58")
    }
    assert live.traded_today(q, date(2026, 11, 20))
    assert not live.traded_today(q, date(2026, 11, 21))
    with pytest.raises(RuntimeError):
        live.parse_quotes({"status": "failure", "remarks": "bad token"})


def test_append_bar_replaces_today_and_leaves_others_nan():
    d = pd.bdate_range("2026-11-18", periods=3)  # 18, 19, 20
    px = {
        f: pd.DataFrame({"A": [1.0, 2, 3], "B": [4.0, 5, 6]}, index=d)
        for f in ("Open", "Close", "Adj Close")
    }
    out = live.append_bar(px, d[2], {"A": dict(o=9.0, h=9.5, l=8.5, c=9.2, v=10)})
    assert len(out["Close"]) == 3 and out["Close"].at[d[2], "A"] == 9.2
    assert out["Adj Close"].at[d[2], "A"] == 9.2 and out["Open"].at[d[2], "A"] == 9.0
    assert np.isnan(out["Close"].at[d[2], "B"]) and out["Close"].at[d[1], "B"] == 5


def test_pick_size_and_pnl():
    c = [dict(ticker=t, rs=r) for t, r in [("A", 0.2), ("B", 0.9), ("C", 0.5)]]
    assert [x["ticker"] for x in live.pick(c, {"B"}, 1)] == ["C"]
    assert live.pick(c, set(), 0) == []
    assert live.size("SB4CEKN", 100.0, 90.0, 1e6, 1e9) == np.floor(1e5 / 100.1)
    # MIXRE: 0.5% risk / Rs 2 stop -> 2,500 sh (Rs 2.5 lakh) capped at 20% = Rs 2 lakh
    assert live.size("MIXRE", 100.0, 98.0, 1e6, 1e9) == np.floor(2e5 / 100.1)
    assert live.size("MIXRE", 100.0, 98.0, 1e6, 50_000) == np.floor(50_000 / 1.002 / 100.1)
    p, ret = live.pnl(1000, 100.0, [(5, 100.0, 1.0, "time")])
    assert -500 < p < -300 and ret < 0  # flat trade loses slippage + STT + stamp + DP
    p2, _ = live.pnl(1001, 100.0, [(3, 110.0, 0.5, "partial"), (5, 110.0, 0.5, "trail")])
    p3, _ = live.pnl(1001, 100.0, [(5, 110.0, 1.0, "trail")])
    assert abs(p2 - p3) < 20  # odd share count: the last leg sells the remainder


def market(n=330, breakout=True, nifty_up=True):
    """Synthetic daily history ending yesterday, two names plus Nifty and NIFTYBEES.

    NIFTYBEES trends steadily up (or down) so the SB4CEKN Kalman gate is known to be open (shut).
    """
    d = pd.bdate_range(end="2026-11-19", periods=n)
    rng = np.random.default_rng(0)
    base = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, n))
    cols = {
        "A.NS": base,
        "B.NS": base[::-1].copy(),
        "^NSEI": base * 200,
        "NIFTYBEES.NS": 250 * np.linspace(1, 1.5, n)[:: 1 if nifty_up else -1],
    }
    c = pd.DataFrame(cols, index=d)
    px = {
        "Open": c * 0.999,
        "High": c * 1.01,
        "Low": c * 0.99,
        "Close": c,
        "Adj Close": c,
        "Volume": pd.DataFrame(5e5, index=d, columns=c.columns),
    }
    return {"px": px, "tick": ["A.NS", "B.NS"], "sectors": {"A.NS": "X", "B.NS": "X"}, "mem": None}


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "STATE", tmp_path)
    monkeypatch.setattr(live, "dhan_ids", lambda: {"A.NS": 1, "B.NS": 2, "NIFTYBEES.NS": 3})
    return tmp_path


def quotes(d, a_close, ltt="20/11/2026 15:19:58"):
    last = d["px"]["Close"].iloc[-1]
    q = {
        i: dict(o=last[t], h=last[t] * 1.005, l=last[t] * 0.995, c=last[t], v=4e5, ltt=ltt)
        for t, i in {"A.NS": 1, "B.NS": 2, "NIFTYBEES.NS": 3}.items()
    }
    q[1].update(o=last["A.NS"] * 1.005, l=last["A.NS"] * 1.0, h=a_close * 1.002, c=a_close, v=9e5)
    return q


def test_job_close_buys_the_breakout_only(state, monkeypatch):
    d = market()
    pd.to_pickle(d, state / "hist.pkl")
    a_last = d["px"]["Close"]["A.NS"].iloc[-1]
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: quotes(d, a_last * 1.06))
    out = live.job_close(NOW)
    led = live.ledger()
    assert list(led.ticker) == ["A.NS"] and "BUY A " in out
    r = led.iloc[0]
    assert r.status == "open" and np.isclose(r.entry, a_last * 1.06) and np.isclose(r.stop, a_last)
    assert r.qty == np.floor(0.10 * live.CAPITAL / (r.entry * 1.001))
    # same day again: already held, no second buy
    live.job_close(NOW)
    assert len(live.ledger()) == 1


def test_job_close_on_a_holiday_does_nothing(state, monkeypatch):
    d = market()
    pd.to_pickle(d, state / "hist.pkl")
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: quotes(d, 1.0, ltt="19/11/2026 15:29:59"))
    assert "market closed" in live.job_close(NOW)
    assert live.ledger().empty


def test_eod_closes_time_exit_and_books_pnl(state, monkeypatch):
    d = market()
    days = d["px"]["Close"].index
    sig = days[-4]  # entry day + 4 more sessions (today is the 5th) -> time exit at today's close
    c_sig = d["px"]["Close"].at[sig, "A.NS"]
    row = dict(
        book="SB4CEKN",
        ticker="A.NS",
        signal_date=sig.date(),
        entry_date=sig.date(),
        entry=c_sig,
        stop=c_sig * 0.9,
        qty=100,
        rs=0.5,
        status="open",
    )
    live.save(pd.DataFrame([row], columns=live.COLS))
    today_bar = {
        t: dict(o=v, h=v * 1.001, l=v * 0.999, c=v, v=5e5)
        for t, v in d["px"]["Close"].iloc[-1].items()
    }
    full = {**d, "px": live.append_bar(d["px"], TODAY, today_bar)}
    monkeypatch.setattr(live, "history", lambda: full)
    out = live.job_eod(datetime(2026, 11, 20, 16, 30, tzinfo=live.IST))
    closed = pd.read_csv(state / "closed.csv")
    assert list(closed.reason) == ["time"] and closed.exit_date.iloc[0] == "2026-11-20"
    assert "CLOSED SB4CEKN A time" in out and live.ledger().query("status == 'open'").empty
    assert np.isclose(live.equity("SB4CEKN"), live.CAPITAL + closed.pnl.iloc[0])


def test_eod_without_todays_bar_does_nothing(state, monkeypatch):
    monkeypatch.setattr(live, "history", market)
    assert "no bar for today" in live.job_eod(datetime(2026, 11, 20, 16, 30, tzinfo=live.IST))


def test_job_open_fills_pending_and_skips_gap_below_stop(state, monkeypatch):
    rows = [
        dict(
            book="MIXRE",
            ticker="A.NS",
            signal_date="2026-11-19",
            entry_date=None,
            entry=None,
            stop=95.0,
            qty=None,
            rs=0.9,
            status="pending",
        ),
        dict(
            book="MIXRE",
            ticker="B.NS",
            signal_date="2026-11-19",
            entry_date=None,
            entry=None,
            stop=95.0,
            qty=None,
            rs=0.8,
            status="pending",
        ),
    ]
    live.save(pd.DataFrame(rows, columns=live.COLS))
    q = {
        1: dict(o=100.0, h=101, l=99, c=100.5, v=1e5, ltt="20/11/2026 09:19:59"),
        2: dict(o=94.0, h=95, l=93, c=94.5, v=1e5, ltt="20/11/2026 09:19:59"),
    }
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: q)
    out = live.job_open(datetime(2026, 11, 20, 9, 20, tzinfo=live.IST))
    led = live.ledger().set_index("ticker")
    assert led.at["A.NS", "status"] == "open" and led.at["A.NS", "entry"] == 100.0
    assert led.at["A.NS", "qty"] == live.size("MIXRE", 100.0, 95.0, live.CAPITAL, live.CAPITAL)
    assert led.at["B.NS", "status"] == "skipped" and "SKIP B" in out


def test_report_counts_closed_trades(state):
    pd.DataFrame(
        {
            "book": ["SB4CEKN", "SB4CEKN", "MIXRE"],
            "ret_pct": [5.0, -2.0, 1.0],
            "pnl": [500, -200, 100],
        }
    ).to_csv(state / "closed.csv", index=False)
    out = live.job_report(NOW)
    assert "SB4CEKN: 2 closed, win 50% (34.2%), mean +1.50%" in out and "MIXRE: 1 closed" in out


def test_zero_risk_entries_are_skipped(state, monkeypatch):
    rows = [
        dict(
            book="MIXRE",
            ticker="A.NS",
            signal_date="2026-11-19",
            entry_date=None,
            entry=None,
            stop=100.0,
            qty=None,
            rs=0.9,
            status="pending",
        ),
    ]
    live.save(pd.DataFrame(rows, columns=live.COLS))
    q = {1: dict(o=100.0, h=101, l=99, c=100.5, v=1e5, ltt="20/11/2026 09:19:59")}
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: q)
    live.job_open(datetime(2026, 11, 20, 9, 20, tzinfo=live.IST))
    assert live.ledger().status.iloc[0] == "skipped"  # open == stop: no stop distance
    d = market()
    pd.to_pickle(d, state / "hist.pkl")
    a_last = d["px"]["Close"]["A.NS"].iloc[-1]
    bq = quotes(d, a_last * 1.06)
    bq[1]["l"] = bq[1]["c"]  # breakout closing on its low: entry == stop
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: bq)
    live.job_close(NOW)
    assert (live.ledger().book == "SB4CEKN").sum() == 0


def test_close_flags_time_exits_and_eod_keeps_running_trades(state, monkeypatch):
    d = market()
    pd.to_pickle(d, state / "hist.pkl")
    days = d["px"]["Close"].index
    c = d["px"]["Close"]["B.NS"]
    rows = [
        dict(
            book="SB4CEKN",
            ticker="B.NS",
            signal_date=days[-4].date(),
            entry_date=days[-4].date(),
            entry=c.iloc[-4],
            stop=c.iloc[-4] * 0.8,
            qty=10,
            rs=0.5,
            status="open",
        ),
        dict(
            book="SB4CEKN",
            ticker="A.NS",
            signal_date=days[-1].date(),
            entry_date=days[-1].date(),
            entry=d["px"]["Close"]["A.NS"].iloc[-1],
            stop=1.0,
            qty=10,
            rs=0.5,
            status="open",
        ),
    ]
    live.save(pd.DataFrame(rows, columns=live.COLS))
    monkeypatch.setattr(
        live, "dhan_quotes", lambda ids: quotes(d, d["px"]["Close"]["A.NS"].iloc[-1])
    )
    out = live.job_close(NOW)
    assert "SELL B at the close" in out and "SELL A" not in out
    today_bar = {t: dict(o=v, h=v, l=v, c=v, v=5e5) for t, v in d["px"]["Close"].iloc[-1].items()}
    monkeypatch.setattr(
        live, "history", lambda: {**d, "px": live.append_bar(d["px"], TODAY, today_bar)}
    )
    live.job_eod(datetime(2026, 11, 20, 16, 30, tzinfo=live.IST))
    led = live.ledger()
    assert list(led.loc[led.status == "open", "ticker"]) == ["A.NS"]  # day 2 of 5: still open


def test_due_today_ignores_exits_on_earlier_days():
    d = market()
    days, c = d["px"]["Close"].index, d["px"]["Close"]["A.NS"]
    row = dict(
        book="SB4CEKN",
        ticker="A.NS",
        signal_date=days[-6].date(),
        entry_date=days[-6].date(),
        entry=c.iloc[-6],
        stop=1.0,
        qty=10,
        rs=0.5,
        status="open",
    )
    led = pd.DataFrame([row], columns=live.COLS)
    P = live.panel(d)
    assert live.due_today(P, led, "SB4CEKN") == []  # time exit was yesterday's close
    led.loc[0, ["signal_date", "entry_date", "entry"]] = [
        days[-5].date(),
        days[-5].date(),
        c.iloc[-5],
    ]
    assert live.due_today(P, led, "SB4CEKN") == ["SELL A at the close (5-session time exit)"]


def test_guards_against_partial_bars_and_missing_history(state, monkeypatch):
    called = []
    monkeypatch.setattr(live, "history", lambda: called.append(1))
    assert "refused" in live.job_eod(datetime(2026, 11, 20, 13, 5, tzinfo=live.IST))
    assert "refused" in live.job_bootstrap(datetime(2026, 11, 20, 13, 5, tzinfo=live.IST))
    assert called == []  # no download while the day's bar is still forming
    assert "run the bootstrap job" in live.job_close(NOW)
    monkeypatch.setattr(live, "history", market)
    assert "History cached: 4 symbols" in live.job_bootstrap(
        datetime(2026, 11, 21, 11, 0, tzinfo=live.IST)
    )


def test_job_close_skips_breakouts_while_nifty_kalman_is_down(state, monkeypatch):
    d = market(nifty_up=False)
    pd.to_pickle(d, state / "hist.pkl")
    a_last = d["px"]["Close"]["A.NS"].iloc[-1]
    monkeypatch.setattr(live, "dhan_quotes", lambda ids: quotes(d, a_last * 1.06))
    live.job_close(NOW)
    assert live.ledger().empty


def test_stalled_scrip_download_times_out_and_keeps_no_partial_cache(tmp_path, monkeypatch):
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)  # accepts the connection, never answers
    monkeypatch.setattr(live, "STATE", tmp_path)
    monkeypatch.setattr(live, "SCRIP", f"http://127.0.0.1:{srv.getsockname()[1]}/scrip.csv")
    monkeypatch.setattr(live, "SCRIP_TIMEOUT", 0.5)
    try:
        with pytest.raises(TimeoutError):
            live.dhan_ids()
    finally:
        srv.close()
    assert not (tmp_path / "scrip.csv").exists() and not (tmp_path / "scrip.tmp").exists()
