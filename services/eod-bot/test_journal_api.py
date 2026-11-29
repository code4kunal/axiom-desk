from pathlib import Path

import journal_api as ja
import pandas as pd
import pytest
from fastapi.testclient import TestClient

HITS = pd.DataFrame(
    {
        "date": ["2024-06-10", "2024-06-12", "2024-06-12"],
        "symbol": ["TRENT", "TRENT", "DIXON"],
        "screener": ["tight_flag", "qm_breakout", "tight_flag"],
    }
)
TRADES = pd.DataFrame(
    {
        "symbol": ["TRENT", "DIXON", "IRFC"],
        "screener": ["tight_flag", "tight_flag", "tight_flag"],
        "mode": ["3r", "3r", "3r"],
        "signal": ["2024-06-10", "2024-06-12", "2024-06-12"],
        "fill": ["2024-06-11", "2024-06-13", "2024-06-13"],
        "exit_date": ["2024-06-20", "2024-06-14", "2024-06-21"],  # IRFC open: last bar
        "sl_pct": [0.02, 0.04, 0.05],
        "risk_pct": [0.02, 0.04, 0.05],
        "r": [3.0, -1.0, 0.4],
        "open": [False, False, True],
        "why": ["target", "stop", "open"],
    }
)


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    HITS.to_csv(tmp_path / "h.csv", index=False)
    TRADES.to_csv(tmp_path / "t.csv", index=False)
    f = {"hits": tmp_path / "h.csv", "trades": tmp_path / "t.csv", "intraday": tmp_path / "x.csv"}
    monkeypatch.setattr(ja, "FILES", f)
    monkeypatch.setattr(ja, "_cache", {})
    return f


@pytest.fixture
def client(files: dict[str, Path]) -> TestClient:
    return TestClient(ja.app)


def test_day_splits_hits_entries_exits_and_holdings(client: TestClient) -> None:
    d = client.get("/api/day/2024-06-12").json()
    assert {h["symbol"] for h in d["hits"]} == {"TRENT", "DIXON"}
    assert next(h for h in d["hits"] if h["symbol"] == "TRENT")["confluence"] == 2
    assert [x["symbol"] for x in d["holding"]] == ["TRENT"]
    assert [x["symbol"] for x in client.get("/api/day/2024-06-13").json()["entered"]] == [
        "DIXON",
        "IRFC",
    ]


def test_open_trade_is_held_on_the_last_bar_not_exited(client: TestClient) -> None:
    d = client.get("/api/day/2024-06-21").json()
    assert d["exited"] == []
    assert [x["symbol"] for x in d["holding"]] == ["IRFC"]


def test_days_include_fill_and_exit_dates_without_hits(client: TestClient) -> None:
    days = {d["date"]: d for d in client.get("/api/days").json()}
    assert days["2024-06-13"]["hits"] == 0 and days["2024-06-13"]["entered"] == 2
    assert days["2024-06-14"]["exited"] == 1
    assert "2024-06-21" not in days  # only an open trade's mark date
    assert client.get("/api/meta").json()["last"] == "2024-06-20"


def test_days_and_day_work_without_a_trades_file(
    client: TestClient, files: dict[str, Path]
) -> None:
    files["trades"].unlink()
    assert [d["date"] for d in client.get("/api/days").json()] == ["2024-06-10", "2024-06-12"]
    assert client.get("/api/day/2024-06-12").json()["holding"] == []


def test_symbols_lists_hits_and_trades_once(client: TestClient) -> None:
    assert client.get("/api/symbols").json() == ["DIXON", "IRFC", "TRENT"]


def test_trades_filter_by_outcome(client: TestClient) -> None:
    assert [x["symbol"] for x in client.get("/api/trades?outcome=loss").json()] == ["DIXON"]
    assert [x["symbol"] for x in client.get("/api/trades?outcome=open").json()] == ["IRFC"]


def test_bars_without_snapshot_says_how_to_make_it(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ja, "UI", tmp_path)
    r = client.get("/api/bars/TRENT")
    assert r.status_code == 503 and "ui_export.py" in r.json()["detail"]


def test_book_is_a_sized_account_not_a_sum_of_r(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trades = tmp_path / "t.csv"
    cols = "mode,symbol,screener,signal,fill,exit_date,open,r,risk_pct,sl_pct,"
    rows = cols + "nifty_ext50,nifty_sma20_up,t2108,rs_5,rs_21,rs_rank,why\n"
    rest = "2024-01-01,2024-01-02,2024-01-09,False,-1.0,0.05,0.05,1,1,50,0.9,0.9,0.9,stop"
    for i in range(30):  # 30 losers on one day: a sum of R says -30R, a 5-slot account loses 5%
        rows += f"confirm_partial,S{i},qm_episodic_pivot,{rest}\n"
    trades.write_text(rows)
    hits = tmp_path / "h.csv"
    hits.write_text(
        "date,symbol,screener\n"
        + "".join(f"2024-01-01,S{i},qm_episodic_pivot\n" for i in range(30))
    )
    ui = tmp_path / "ui"
    ui.mkdir()
    ja.duckdb.connect().execute(
        "copy (select * from (values ('2024-01-02', 100.0), ('2024-01-09', 101.0)) v(date, close))"
        f" to '{ui / 'nifty.parquet'}' (format parquet)"
    )
    monkeypatch.setattr(ja, "FILES", {**ja.FILES, "trades": trades, "hits": hits})
    monkeypatch.setattr(ja, "UI", ui)
    monkeypatch.setattr("journal_api._cache", {})
    b = ja.book(slots=5)
    assert (b["trades"], b["skipped"]) == (5, 25)
    end = b["curve"][-1]["value"]
    assert 94 < end < 96  # 5 x -1R at 1% risk, less cost
    assert b["nifty"][-1]["value"] == 101.0


def test_live_reads_positions_and_hides_broker_responses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import live

    path = tmp_path / "live.db"
    con = live.connect(path)
    row = {
        "symbol": "ABC",
        "security_id": "1",
        "source": "manual",
        "state": "managed",
        "opened": "2026-11-02",
        "qty": 10,
        "avg_price": 100.0,
        "init_stop": 95.0,
    }
    pid = live.insert_position(con, row)
    sql = (
        "insert into actions(ts,position_id,kind,mode,payload,response,status) "
        "values('t',?,'place_gtt','paper','{}','{\"secret\": 1}','logged')"
    )
    con.execute(sql, (pid,))
    con.commit()
    monkeypatch.setattr(live, "DB", path)
    out = ja.live_book()
    assert out["positions"][0]["symbol"] == "ABC"
    assert "response" not in out["actions"][0]
