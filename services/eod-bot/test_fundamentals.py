import fundamentals as f
import pandas as pd

FY = pd.to_datetime(["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])


def check(
    price: float = 200,
    ttm: float = 12,
    eps: tuple[float, ...] = (5, 6, 8, 10),
    close: tuple[float, ...] = (100, 120, 200, 250),
    bv: tuple[float, ...] = (50, 55, 60, 65),
    bv_now: float = 70,
) -> dict[str, float]:
    return f.value_check(
        price, ttm, pd.Series(eps, FY), bv_now, pd.Series(close, FY), pd.Series(bv, FY)
    )


def test_cheap_vs_own_history_with_record_earnings_passes() -> None:
    r = check()  # P/E 16.7 vs mean ~22.4; P/B 2.86 vs mean ~2.81 -> fails P/B
    assert r["eps_at_peak"] and r["pe_below_median"] and not r["pb_below_median"] and not r["ok"]
    r = check(price=150)  # P/E 12.5, P/B 2.14
    assert r["ok"]


def test_earnings_below_peak_fails() -> None:
    assert not check(price=150, ttm=9)["eps_at_peak"]


def test_loss_years_ignored_and_loss_now_fails() -> None:
    r = check(price=150, eps=(-5, 6, 8, 10))
    assert r["years"] == 3
    assert not check(price=150, ttm=-1)["ok"]


def test_ttm_needs_four_consecutive_quarters() -> None:
    eps: list[float] = [1, 2, 3, 4]
    q = pd.Series(
        eps,
        pd.to_datetime(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]),
    )
    assert f.ttm_sum(q) == 10
    gap = pd.Series(
        eps,
        pd.to_datetime(["2025-03-31", "2025-12-31", "2026-06-30", "2026-09-30"]),
    )
    assert pd.isna(f.ttm_sum(gap))


def test_pe_above_own_mean_fails() -> None:
    r = check(price=150, close=(50, 60, 70, 80), bv=(10, 10, 10, 10))  # P/E 12.5 vs mean ~9.2
    assert r["pb_below_median"] and r["eps_at_peak"] and not r["pe_below_median"] and not r["ok"]


def test_median_ignores_tiny_earnings_outlier_year() -> None:
    # P/E history 1000, 20, 25, 25: mean ~268 would call P/E 25 "cheap"; median 25 does not
    r = check(price=300, ttm=12, eps=(0.1, 6, 8, 10), close=(100, 120, 200, 250))
    assert r["pe_median"] == 25 and not r["pe_below_median"]


def test_line_reads_one_item_across_fiscal_dates() -> None:
    dates = pd.to_datetime(["2024-03-31", "2025-03-31"])
    stmt = pd.DataFrame([[1.5, 2.5], [10.0, 20.0]], index=["Diluted EPS", "Revenue"], columns=dates)
    row = f.statement_line(stmt, "Diluted EPS")
    assert list(row) == [1.5, 2.5] and list(row.index) == list(dates)
