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
