import fundamentals as f
import pandas as pd

FY = pd.to_datetime(["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])


def check(
    price=200,
    ttm=12,
    eps=(5, 6, 8, 10),
    close=(100, 120, 200, 250),
    bv=(50, 55, 60, 65),
    bv_now=70,
):
    return f.value_check(
        price, ttm, pd.Series(eps, FY), bv_now, pd.Series(close, FY), pd.Series(bv, FY)
    )


def test_cheap_vs_own_history_with_record_earnings_passes():
    r = check()  # P/E 16.7 vs mean ~22.4; P/B 2.86 vs mean ~2.81 -> fails P/B
    assert r["eps_at_peak"] and r["pe_below_median"] and not r["pb_below_median"] and not r["ok"]
    r = check(price=150)  # P/E 12.5, P/B 2.14
    assert r["ok"]


def test_earnings_below_peak_fails():
    assert not check(price=150, ttm=9)["eps_at_peak"]


def test_loss_years_ignored_and_loss_now_fails():
    r = check(price=150, eps=(-5, 6, 8, 10))
    assert r["years"] == 3
    assert not check(price=150, ttm=-1)["ok"]


def test_ttm_needs_four_consecutive_quarters():
    q = pd.Series(
        [1, 2, 3, 4],
        pd.to_datetime(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]),
    )
    assert f._ttm(q) == 10
    gap = pd.Series(
        [1, 2, 3, 4],
        pd.to_datetime(["2025-03-31", "2025-12-31", "2026-06-30", "2026-09-30"]),
    )
    assert pd.isna(f._ttm(gap))


def test_pe_above_own_mean_fails():
    r = check(price=150, close=(50, 60, 70, 80), bv=(10, 10, 10, 10))  # P/E 12.5 vs mean ~9.2
    assert r["pb_below_median"] and r["eps_at_peak"] and not r["pe_below_median"] and not r["ok"]


def test_median_ignores_tiny_earnings_outlier_year():
    # P/E history 1000, 20, 25, 25: mean ~268 would call P/E 25 "cheap"; median 25 does not
    r = check(price=300, ttm=12, eps=(0.1, 6, 8, 10), close=(100, 120, 200, 250))
    assert r["pe_median"] == 25 and not r["pe_below_median"]
