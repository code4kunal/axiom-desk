import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any

import duckdb
import journal_api as ja
import numpy as np
import pandas as pd
import pytest
import store
import top10
from fastapi.testclient import TestClient

IST = top10.IST


def setup(symbol: str, screener: str, entry: float = 100.0) -> dict[str, Any]:
    return {"symbol": symbol, "screener": screener, "side": "long", "entry": entry,
            "stop": entry * 0.95, "target": entry * 1.15, "status": "pending",
            "signal": "2026-11-27"}  # fmt: skip


RS = pd.DataFrame(
    {
        "rs_rank": [0.99, 0.5, 0.7, 0.9],
        "rs_21": [0.99, 0.5, 0.7, 0.9],
        "rs_5": [0.99, 0.5, 0.7, 0.9],
    },
    index=pd.Index(["HI", "EPLOW", "MID", "TWO"], name="symbol"),
)
NO_HISTORY = pd.DataFrame(columns=["date", "symbol", "screener"])


def test_episodic_pivots_rank_ahead_of_higher_rs_setups() -> None:
    b = pd.DataFrame([setup("HI", "qm_leaders"), setup("EPLOW", "qm_episodic_pivot")])
    assert top10.rank(b, NO_HISTORY, RS)["symbol"].tolist() == ["EPLOW", "HI"]


def test_within_a_tier_confluence_beats_rs_then_rs_breaks_ties() -> None:
    b = pd.DataFrame([setup("HI", "qm_leaders"), setup("MID", "tight_flag")])
    hist = pd.DataFrame({"date": ["2026-11-20"], "symbol": ["MID"], "screener": ["stockbee_4pct"]})
    r = top10.rank(b, hist, RS)
    assert r["symbol"].tolist() == ["MID", "HI"]
    assert r["confluence"].tolist() == [2, 1]
    old = pd.DataFrame({"date": ["2026-11-01"], "symbol": ["MID"], "screener": ["stockbee_4pct"]})
    assert top10.rank(b, old, RS)["symbol"].tolist() == ["HI", "MID"]  # outside 14 days


def test_one_row_per_symbol_capped_at_n_with_the_other_screeners_listed() -> None:
    b = pd.DataFrame([setup("TWO", "qm_leaders"), setup("TWO", "tight_flag"), setup("HI", "x"),
                      setup("MID", "x"), setup("EPLOW", "x")])  # fmt: skip
    r = top10.rank(b, NO_HISTORY, RS, n=3)
    assert r["symbol"].tolist() == ["TWO", "HI", "MID"]  # TWO: 2 screeners today
    assert r["rank"].tolist() == [1, 2, 3]
    assert r.iloc[0]["also"] == ["tight_flag"]
    assert "2 screener(s) in 14 days" in r.iloc[0]["reason"]
    assert "no positive net R" in r.iloc[0]["reason"]
    assert "RS 90" in r.iloc[0]["reason"]


def test_a_symbol_with_an_ep_hit_keeps_its_ep_row() -> None:
    b = pd.DataFrame([setup("HI", "qm_leaders", 200), setup("HI", "qm_ep_wide", 210)])
    r = top10.rank(b, NO_HISTORY, RS)
    assert len(r) == 1 and r.iloc[0]["screener"] == "qm_ep_wide" and r.iloc[0]["entry"] == 210
    assert r.iloc[0]["reason"].startswith("episodic pivot")


def wide(days: int = 120, n: int = 50) -> pd.DataFrame:
    idx = pd.Index([d.date().isoformat() for d in pd.bdate_range("2026-01-01", periods=days)])
    return pd.DataFrame(
        {f"S{i}": np.linspace(100, 100 + (i - n / 2), days) for i in range(n)}, index=idx
    )


def nifty(close: "pd.Series[float]") -> pd.DataFrame:
    return pd.DataFrame({"date": close.index, "open": close.values, "high": close.values,
                         "low": close.values, "close": close.values, "volume": 1.0})  # fmt: skip


def test_market_switch_needs_breadth_trend_and_rising_sma20() -> None:
    c = wide()
    up = pd.Series(np.linspace(100, 130, len(c)), index=c.index)
    d = str(c.index[-1])
    t = top10.timing_at(nifty(up), c, d)
    assert t["t2108"] == pytest.approx(48.0)  # S26..S49 rise; S25 is flat
    assert t["ok"] is True
    assert top10.timing_at(nifty(up), c.iloc[:, :24], d)["ok"] is False  # 0 of 24 rise: T2108 0
    down = pd.Series(np.linspace(130, 100, len(c)), index=c.index)
    assert top10.timing_at(nifty(down), c, d)["ok"] is False


def test_rs_is_the_percentile_of_return_across_stocks() -> None:
    c = wide()
    rs = top10.rs_at(c, str(c.index[-1]))
    assert rs.loc["S49", "rs_rank"] == 1.0 and rs.loc["S0", "rs_rank"] == pytest.approx(0.02)


def test_universe_drops_etfs_and_funds() -> None:
    lists = {"equity": {"TCS"}, "etf": {"NIFTYBEES"}}
    assert top10.stocks(["TCS", "NIFTYBEES", "LIQUIDBEES"], lists) == {"TCS"}
    assert top10.stocks(["TCS", "NIFTYBEES"], None) == {"TCS", "NIFTYBEES"}


def test_tradingview_tickers_escape_ampersand_and_hyphen_and_dedupe() -> None:
    assert top10.tv_symbol("M&M") == "NSE:M_M"
    assert top10.tv_symbol("BAJAJ-AUTO") == "NSE:BAJAJ_AUTO"
    assert top10.tv_watchlist(["TCS", "M&M", "TCS"]) == "NSE:TCS,NSE:M_M"


@pytest.mark.parametrize(
    ("when", "ok"),
    [
        (dt.datetime(2026, 11, 30, 9, 14, tzinfo=IST), False),
        (dt.datetime(2026, 11, 30, 9, 15, tzinfo=IST), True),
        (dt.datetime(2026, 11, 30, 15, 30, tzinfo=IST), True),
        (dt.datetime(2026, 11, 30, 15, 31, tzinfo=IST), False),
        (dt.datetime(2026, 11, 29, 11, 0, tzinfo=IST), False),  # Sunday
        (dt.datetime(2026, 11, 30, 4, 0, tzinfo=dt.UTC), True),  # 09:30 IST
    ],
)
def test_market_open_is_the_ist_cash_session(when: dt.datetime, ok: bool) -> None:
    assert top10.market_open(when) is ok


def test_buy_stop_triggers_at_entry_then_runs_to_stop_or_target() -> None:
    r = setup("HI", "x")
    assert top10.advance([r], {"HI": 99.95}) == [] and r["status"] == "pending"
    assert top10.advance([r], {}) == [] and "ltp" in r  # no quote: nothing moves
    assert top10.advance([r], {"HI": 100.0}) == [r] and r["status"] == "triggered"
    assert r["ltp"] == 100.0
    top10.advance([r], {"HI": 95.0})
    assert r["status"] == "stopped"


def test_strong_start_row_moves_to_opening_range_and_keeps_reward_to_risk() -> None:
    base = setup("HI", "x")  # 3R: 100 / 95 / 115
    row = top10.strong_start_row(base, {"entry": 102.0, "stop": 100.0}, 0.05)
    assert (row["entry"], row["stop"], row["target"], row["status"]) == (
        102.0,
        100.0,
        108.0,
        "pending",
    )
    assert base["entry"] == 100.0


# --- endpoints, on a temporary watchlist.db and ui/*.parquet ---------------------------------


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    dates = [d.date().isoformat() for d in pd.bdate_range("2025-08-01", "2026-11-27")]
    n = len(dates)
    bars = pd.concat(
        [
            pd.DataFrame({"symbol": s, "date": dates, "close": np.linspace(100, 100 * k, n)})
            for s, k in (("M&M", 1.5), ("TCS", 1.2), ("NIFTYBEES", 0.9))
        ]
    ).assign(
        open=lambda d: d["close"], high=lambda d: d["close"], low=lambda d: d["close"], volume=1.0
    )
    nf = nifty(pd.Series(np.linspace(100, 130, n), index=dates)).assign(name="Nifty 50")
    ui = tmp_path / "ui"
    ui.mkdir()
    mem = duckdb.connect()
    for name, df in (("bars", bars), ("nifty", nf)):
        mem.register("_x", df)
        mem.execute(f"copy _x to '{ui / name}.parquet' (format parquet)")
        mem.unregister("_x")
    con = store.connect(tmp_path / "watchlist.db")
    for sym, sc in (("TCS", "qm_leaders"), ("M&M", "qm_episodic_pivot")):
        store.add(con, "2026-11-30", sym, 0, sc, "long", 100.0, 95.0, 115.0)
    store.add(con, "2026-11-27", "OLD", 0, "qm_leaders", "long", 1.0, 0.5, 2.0)
    con.close()
    monkeypatch.setattr(ja, "UI", ui)
    monkeypatch.setattr(ja, "WATCHLIST", tmp_path / "watchlist.db")
    monkeypatch.setattr(
        ja, "FUNDAMENTALS", tmp_path / "fundamentals.csv"
    )  # absent unless a test writes it
    # TCS passes GARP: net income and revenue +30%, ROE 26%, P/E 120/2.6 = 46, PEG 1.5, mcap 1.2e11
    pd.DataFrame({
        "symbol": "TCS", "fy_end": ["2024-03-31", "2025-03-31"], "revenue": [1e10, 1.3e10],
        "ni": [2e9, 2.6e9], "shares": 1e9, "equity": 1e10,
    }).to_csv(tmp_path / "garp_raw.csv")  # fmt: skip
    monkeypatch.setattr(ja, "GARP_RAW", tmp_path / "garp_raw.csv")
    monkeypatch.setattr(
        ja, "FILES", {k: tmp_path / f"{k}.csv" for k in ("hits", "trades", "intraday")}
    )
    monkeypatch.setattr(ja, "_cache", {})
    monkeypatch.setattr(ja, "_live", {"key": None, "insts": None, "buy": {}, "ss": {}})
    monkeypatch.setattr(ja, "listings", lambda: {"equity": {"M&M", "TCS"}, "etf": {"NIFTYBEES"}})
    return TestClient(ja.app)


def test_top10_lists_the_latest_batch_with_levels_switch_and_tv_string(api: TestClient) -> None:
    d = api.get("/api/top10").json()
    assert (d["source"], d["for_date"], d["asof"], d["batch"], d["ep_in_batch"]) == (
        "watchlist.db", "2026-11-30", "2026-11-27", 2, 1)  # fmt: skip
    assert [r["symbol"] for r in d["rows"]] == ["M&M", "TCS"]
    assert d["rows"][0]["entry"] == 100.0 and d["rows"][0]["ep"] is True
    assert d["tv"] == "NSE:M_M,NSE:TCS"
    assert d["timing"]["ok"] is True and d["timing"]["funds_excluded"] is True
    assert d["timing"]["t2108"] == pytest.approx(100.0)  # NIFTYBEES (falling) left out


def test_top10_rows_carry_the_value_check_or_none(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """fundamentals.csv (fundamentals.py): EPS at a peak and P/E, P/B under their own median."""
    f = tmp_path / "fundamentals.csv"
    pd.DataFrame(
        [{"symbol": "M&M", "pe_now": 20.0, "pe_median": 25.0, "pb_now": 3.0, "pb_median": 4.0,
          "eps_at_peak": True, "pe_below_median": True, "pb_below_median": True, "ok": True}]
    ).to_csv(f, index=False)  # fmt: skip
    monkeypatch.setattr(ja, "FUNDAMENTALS", f)
    d = api.get("/api/top10").json()
    by = {r["symbol"]: r["value"] for r in d["rows"]}
    assert by["M&M"] == {"ok": True, "pe_now": 20.0, "pe_median": 25.0, "pb_now": 3.0,
                         "pb_median": 4.0, "eps_at_peak": True}  # fmt: skip
    assert by["TCS"] is None  # not fetched: unknown, never a pass
    assert d["value_asof"] is not None
    f.unlink()
    d = api.get("/api/top10").json()
    assert d["value_asof"] is None and all(r["value"] is None for r in d["rows"])


def test_top10_keeps_only_ep_or_garp_with_a_stop_within_8pct(
    api: TestClient, tmp_path: Path
) -> None:
    con = store.connect(tmp_path / "watchlist.db")
    store.add(con, "2026-11-30", "M&M", 0, "qm_ep_wide", "long", 100.0, 91.0, 130.0)  # 9% stop
    store.add(con, "2026-11-30", "NIFTYBEES", 0, "qm_leaders", "long", 100.0, 97.0, 110.0)
    con.close()
    d = api.get("/api/top10").json()
    assert [(r["symbol"], r["screener"]) for r in d["rows"]] == [
        ("M&M", "qm_episodic_pivot"), ("TCS", "qm_leaders")]  # fmt: skip
    tcs = d["rows"][1]
    assert tcs["garp"] is True and tcs["reason"].startswith("GARP: net income +30%")
    assert d["filter"]["batch"] == 4 and d["filter"]["edge"] == 3 and d["filter"]["kept"] == 2
    assert d["filter"]["max_stop"] == 0.08 and d["filter"]["garp_asof"] is not None
    (tmp_path / "garp_raw.csv").unlink()  # no statements: GARP unknown, never a pass
    d = api.get("/api/top10").json()
    assert [r["symbol"] for r in d["rows"]] == ["M&M"] and d["filter"]["garp_asof"] is None


def test_top10_with_no_watchlist_is_empty_not_an_error(api: TestClient, tmp_path: Path) -> None:
    (tmp_path / "watchlist.db").unlink()
    d = api.get("/api/top10").json()
    assert d["rows"] == [] and d["for_date"] is None and d["tv"] == ""


def fake_dhan(
    monkeypatch: pytest.MonkeyPatch, prices: dict[str, float], creds: bool = True
) -> list[str]:
    import dhan_io

    calls: list[str] = []
    insts = {"M&M": {"security_id": "1", "tick": 0.05}, "TCS": {"security_id": "2", "tick": 0.05}}
    sids = {"1": "M&M", "2": "TCS"}
    monkeypatch.setattr(dhan_io, "has_creds", lambda: creds)
    monkeypatch.setattr(dhan_io, "client", lambda: (object(), object()))
    monkeypatch.setattr(dhan_io, "instruments", lambda: insts)

    def ltps(_dh: Any, ids: Any) -> dict[str, float]:
        calls.append("ltp")
        return {i: prices[sids[i]] for i in ids if sids[i] in prices}

    def intraday(_dh: Any, sid: str, minutes: int) -> pd.DataFrame:
        calls.append(f"bars {sid}")
        return pd.DataFrame()  # opening range not served: strong start waits

    monkeypatch.setattr(dhan_io, "ltps", ltps)
    monkeypatch.setattr(dhan_io, "intraday", intraday)
    monkeypatch.setattr(dhan_io, "HIST_SLEEP", 0)
    return calls


def at(monkeypatch: pytest.MonkeyPatch, h: int, m: int, day: int = 30) -> None:
    monkeypatch.setattr(ja, "now", lambda: dt.datetime(2026, 11, day, h, m, tzinfo=IST))


def test_live_says_closed_outside_market_hours_and_calls_no_broker(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_dhan(monkeypatch, {"TCS": 101.0})
    at(monkeypatch, 8, 0)
    d = api.get("/api/top10/live").json()
    assert d["state"] == "closed" and calls == []
    assert [r["buy_stop"]["status"] for r in d["rows"]] == ["pending", "pending"]


def test_live_needs_credentials_and_todays_batch(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_dhan(monkeypatch, {}, creds=False)
    at(monkeypatch, 10, 0)
    assert api.get("/api/top10/live").json()["state"] == "no_creds"
    at(monkeypatch, 10, 0, day=27)  # market open, but the batch is for the 30th
    assert api.get("/api/top10/live").json()["state"] == "stale"


def test_live_triggers_buy_stop_on_ltp_and_keeps_state_across_polls(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    prices = {"TCS": 100.5, "M&M": 99.0}
    calls = fake_dhan(monkeypatch, prices)
    at(monkeypatch, 9, 16)
    d = api.get("/api/top10/live").json()
    by = {r["symbol"]: r for r in d["rows"]}
    assert d["state"] == "open"
    assert by["TCS"]["buy_stop"]["status"] == "triggered" and by["TCS"]["ltp"] == 100.5
    assert by["M&M"]["buy_stop"]["status"] == "pending"
    assert calls == ["ltp"]  # before 09:20 no opening-range request
    prices["TCS"] = 99.0  # back under entry: a triggered setup stays triggered
    at(monkeypatch, 9, 21)
    by = {r["symbol"]: r for r in api.get("/api/top10/live").json()["rows"]}
    assert by["TCS"]["buy_stop"]["status"] == "triggered"
    assert by["TCS"]["strong_start"] == {"ok": False, "reason": "buy-stop already triggered"}
    assert "bars 1" in calls and by["M&M"]["strong_start"] is None  # no candle yet: retry


def test_live_strong_start_triggers_on_the_opening_range_high(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dhan_io

    prices = {"M&M": 99.0, "TCS": 90.0}
    fake_dhan(monkeypatch, prices)
    # 3 prior days of 5-min bars closing at 98, then today's first candle: gap +1%, green, rvol 3
    days = [dt.datetime(2026, 11, d, 9, 15) for d in (25, 26, 27)]
    prior = [
        {"date": t, "open": 97.0, "high": 98.5, "low": 96.0, "close": 98.0, "volume": 100.0}
        for t in days
    ]
    orb = {"date": dt.datetime(2026, 11, 30, 9, 15), "open": 98.98, "high": 100.0,
           "low": 98.9, "close": 99.8, "volume": 300.0}  # fmt: skip
    bars = pd.DataFrame([*prior, orb])

    def intraday(_dh: object, sid: str, _minutes: int) -> pd.DataFrame:
        return bars if sid == "1" else pd.DataFrame()

    monkeypatch.setattr(dhan_io, "intraday", intraday)
    at(monkeypatch, 9, 21)
    by = {r["symbol"]: r for r in api.get("/api/top10/live").json()["rows"]}
    ss = by["M&M"]["strong_start"]
    assert ss["ok"] is True and ss["row"]["entry"] == 100.05 and ss["row"]["stop"] == 98.9
    assert ss["row"]["status"] == "pending"
    prices["M&M"] = 100.1  # above the opening-range high
    by = {r["symbol"]: r for r in api.get("/api/top10/live").json()["rows"]}
    assert by["M&M"]["strong_start"]["row"]["status"] == "triggered"


def test_concurrent_polls_fetch_each_opening_range_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two tabs poll at once (FastAPI runs sync endpoints in a thread pool): one Dhan bars call per
    symbol, not one per tab."""
    import threading
    import time

    import dhan_io
    import entries

    calls = fake_dhan(monkeypatch, {"M&M": 99.0, "TCS": 90.0})

    def slow(_dh: object, sid: str, _minutes: int) -> pd.DataFrame:
        calls.append(f"bars {sid}")
        time.sleep(0.2)  # a real Dhan round trip; lets the other poll catch up
        return pd.DataFrame({"date": [dt.datetime(2026, 11, 30, 9, 15)]})

    monkeypatch.setattr(dhan_io, "intraday", slow)

    def weak(*_a: object, **_k: object) -> dict[str, Any]:
        return {"ok": False, "reason": "weak"}

    def one(*_a: object, **_k: object) -> float:
        return 1.0

    monkeypatch.setattr(entries, "strong_start", weak)
    monkeypatch.setattr(entries, "daily_range", one)
    at(monkeypatch, 9, 21)
    ts = [threading.Thread(target=ja.top10_live) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(c for c in calls if c.startswith("bars")) == ["bars 1", "bars 2"]


def test_watchlist_is_opened_read_only(tmp_path: Path) -> None:
    con = store.connect(tmp_path / "watchlist.db")
    store.add(con, "2026-11-30", "TCS", 0, "qm_leaders", "long", 100.0, 95.0, 115.0)
    con.close()
    before = (tmp_path / "watchlist.db").stat().st_mtime_ns
    assert top10.latest_batch(tmp_path / "watchlist.db")["symbol"].tolist() == ["TCS"]
    assert (tmp_path / "watchlist.db").stat().st_mtime_ns == before
    assert top10.latest_batch(tmp_path / "missing.db").empty
    with pytest.raises(sqlite3.OperationalError):
        ro = sqlite3.connect(f"file:{tmp_path / 'watchlist.db'}?mode=ro", uri=True)
        ro.execute("delete from setups")


def test_select_checks_stop_width_on_shorts_too() -> None:
    b = pd.DataFrame({"screener": "qm_episodic_pivot", "side": ["long", "short", "short"],
                      "entry": 100.0, "stop": [95.0, 120.0, 105.0]})  # fmt: skip
    kept, counts = top10.select(b)
    assert list(kept["stop"]) == [95.0, 105.0] and counts["kept"] == 2  # 20% short stop dropped
