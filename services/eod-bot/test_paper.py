import numpy as np
import pandas as pd
import paper
import pytest


def series(closes: list[float], vols: list[float], start: str = "2026-01-01") -> pd.DataFrame:
    c = np.array(closes, float)
    d = pd.bdate_range(start, periods=len(c)).date.astype(str)
    return pd.DataFrame(
        {"date": d, "open": c, "high": c + 0.5, "low": c - 0.5, "close": c, "volume": vols}
    )


BASE = [100.0] * 60
VOL = [1000.0] * 60


def test_pending_then_expired_without_a_confirmed_close():
    df = series([*BASE, 100.5, 100.6], [*VOL, 3000, 3000])
    s = paper.paper_status(df, df["date"].iloc[59], entry=101, stop=99, target=107)
    assert s["status"] == "pending"
    df = series([*BASE, *[100.5] * 6], [*VOL, *[3000] * 6])  # 6 sessions, none confirmed
    assert paper.paper_status(df, df["date"].iloc[59], 101, 99, 107)["status"] == "expired"


def test_confirmed_close_opens_then_target_closes_at_3r():
    df = series([*BASE, 102.0, 103.0], [*VOL, 2000, 1000])  # day 60 closes above 101 on 2x volume
    s = paper.paper_status(df, df["date"].iloc[59], 101, 99, 107)
    assert s["status"] == "open" and s["entry"] == 102 and s["fill_date"] == df["date"].iloc[60]
    df = series(
        [*BASE, 102.0, 104.0, 110.8], [*VOL, 2000, 1000, 1000]
    )  # risk 3 -> target 111, high 111.3 hits it
    s = paper.paper_status(df, df["date"].iloc[59], 101, 99, 107)
    assert s["status"] == "closed" and s["r"] == pytest.approx(3.0)


def test_low_volume_close_is_not_a_fill():
    df = series([*BASE, 102.0], [*VOL, 1200])  # above entry, only 1.2x volume
    assert paper.paper_status(df, df["date"].iloc[59], 101, 99, 107)["status"] == "pending"


@pytest.mark.parametrize("waited,status", [(4, "pending"), (5, "expired")])
def test_expiry_boundary_is_the_entry_window(waited: int, status: str):
    df = series([*BASE, *[100.5] * waited], [*VOL, *[3000] * waited])
    assert paper.paper_status(df, df["date"].iloc[59], 101, 99, 107)["status"] == status


def rotation_panel(periods: int, start: str = "2024-01-01"):
    dates = pd.bdate_range(start, periods=periods).date.astype(str)
    rng = np.random.default_rng(1)
    up = 100 * np.cumprod(1.003 + rng.normal(0, 0.005, periods))
    flat = 100 * np.cumprod(1 + rng.normal(0, 0.005, periods))
    close = pd.DataFrame({"UP": up, "FLAT": flat}, index=dates)
    return close, close * 1e6


@pytest.fixture
def small_rotation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paper.rm, "ROT_N", 1)
    monkeypatch.setattr(paper.rm, "ROT_UNIV", 2)
    monkeypatch.setattr(paper, "ROT_START", "2025-02-01")


@pytest.mark.usefixtures("small_rotation")
def test_rotation_book_closed_then_open_and_first_month_buys_everything():
    close, turnover = rotation_panel(340)  # ends mid-April
    nxt = (pd.Timestamp(close.index[-1]) + pd.offsets.BDay(1)).date().isoformat()
    book = paper.rotation_book(close, close, turnover, nxt)
    assert [r["status"] for r in book] == ["closed", "open"]
    first = book[0]
    assert first["signal"] == "2025-02-28" and first["buy"] == "UP" and first["sell"] == ""
    i = list(close.index)
    a, b = i.index(first["entry_date"]), i.index(first["exit_date"])
    up = close["UP"].to_numpy()
    assert first["r"] == pytest.approx(100 * (up[b] / up[a] - 1 - paper.rm.COST))
    assert book[1]["r"] == pytest.approx(100 * (up[-1] / up[b] - 1))  # same pick: no cost


@pytest.mark.usefixtures("small_rotation")
def test_rotation_book_month_end_close_is_a_rebalance_but_mid_month_is_not():
    close, turnover = rotation_panel(340)
    close, turnover = close.loc[:"2025-03-31"], turnover.loc[:"2025-03-31"]
    book = paper.rotation_book(close, close, turnover, "2025-04-01")
    assert book[-1]["status"] == "rebalance" and book[-1]["signal"] == "2025-03-31"
    assert book[-2]["status"] == "open"  # March holding marked at the last close
    mid = paper.rotation_book(close.iloc[:-1], close.iloc[:-1], turnover.iloc[:-1], "2025-03-31")
    assert [(r["signal"], r["status"]) for r in mid] == [("2025-02-28", "open")]  # held to April


@pytest.mark.usefixtures("small_rotation")
def test_rotation_ignores_months_before_go_live(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paper, "ROT_START", "2025-03-01")
    close, turnover = rotation_panel(340)
    nxt = (pd.Timestamp(close.index[-1]) + pd.offsets.BDay(1)).date().isoformat()
    book = paper.rotation_book(close, close, turnover, nxt)
    assert [(r["signal"], r["buy"]) for r in book] == [("2025-03-31", "UP")]  # Feb is pre-go-live


def test_rotation_report_cash_variant_skips_risk_off_months():
    res = pd.DataFrame([
        {"signal": "a", "status": "closed", "r": 5.0, "bench": 1.0, "exposure": 0.6},
        {"signal": "b", "status": "closed", "r": -8.0, "bench": -4.0, "exposure": 0.0},
    ])  # fmt: skip
    text = paper.rotation_report(res, [])
    assert "always -3.0%, cash-in-risk-off +5.0%, basket -3.0%" in text
