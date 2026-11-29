import learn
import pandas as pd
import pytest


def trades(rows: list[tuple[str, str, str, float, float]]) -> pd.DataFrame:
    """rows: (mode, signal, exit_date, r, rs_rank)"""
    t = pd.DataFrame(rows, columns=["mode", "signal", "exit_date", "r", "rs_rank"])
    return t.assign(screener="s", exposure=1.0, sl_pct=1.0, open=False)  # cost ~0.0025R


def year_of(mode: str, r: float, start: str, n: int = 30, rs: float = 0.95):
    days = pd.date_range(start, periods=n, freq="7D")
    return [(mode, d.date().isoformat(), (d + pd.Timedelta(days=3)).date().isoformat(),
             r + (0.5 if i % 2 else -0.5), rs) for i, d in enumerate(days)]  # fmt: skip


def test_score_needs_min_trades_and_penalises_noise():
    assert learn.score(pd.Series([5.0] * (learn.MIN_TRADES - 1))) == float("-inf")
    steady, noisy = pd.Series([0.5, 0.6] * 15), pd.Series([-3.0, 4.3] * 15)  # noisy has higher mean
    assert learn.score(steady) > learn.score(noisy)


def test_walk_forward_uses_only_past_closed_trades():
    # 2024: mode "a" wins, "b" loses. 2025-Q1: the reverse. Learner must still pick "a" for Q1.
    rows = year_of("a", 1.0, "2024-01-01", 50) + year_of("b", -1.0, "2024-01-01", 50)
    rows += year_of("a", -1.0, "2025-01-06", 12) + year_of("b", 2.0, "2025-01-06", 12)
    wf = learn.walk_forward(trades(rows), "2025-01-01")
    q1 = wf[wf["quarter"] == "2025-01-01"]
    assert set(q1["mode"]) == {"a"} and q1["net_r"].mean() < 0


def test_trade_still_open_at_quarter_start_is_not_in_training():
    # only winner closes AFTER the quarter starts -> no qualifying rule -> cash
    rows = year_of("a", 1.0, "2024-01-01", 50)  # 50 winners signalled in 2024...
    rows = [(m, s, "2025-02-01", r, rs) for m, s, _, r, rs in rows]  # ...all closing in Q1
    rows += year_of("a", 1.0, "2025-01-06", 5)
    wf = learn.walk_forward(trades(rows), "2025-01-01")
    assert wf[wf["quarter"] == "2025-01-01"]["rule"].tolist() == ["cash"]


def test_no_positive_rule_means_cash():
    rows = year_of("a", -1.0, "2024-01-01", 50) + year_of("a", 1.0, "2025-01-06", 5)
    wf = learn.walk_forward(trades(rows), "2025-01-01")
    assert wf[wf["quarter"] == "2025-01-01"]["rule"].tolist() == ["cash"]


def test_rs_filter_is_learned():
    rows = year_of("a", 1.0, "2024-01-01", 50, rs=0.95) + year_of(
        "a", -2.0, "2024-01-02", 50, rs=0.5
    )
    rows += year_of("a", 1.0, "2025-01-06", 5, rs=0.95) + year_of(
        "a", -2.0, "2025-01-07", 5, rs=0.5
    )
    wf = learn.walk_forward(trades(rows), "2025-01-01")
    assert wf[wf["quarter"] == "2025-01-01"]["rs_rank"].min() >= 0.8


def book(rows: list[tuple[str, str, float, float]]) -> pd.DataFrame:
    """rows: (fill, exit_date, net_r, sl_pct)"""
    t = pd.DataFrame(rows, columns=["fill", "exit_date", "net_r", "sl_pct"])
    return t.assign(symbol=[f"S{i}" for i in range(len(t))])


def test_portfolio_risks_fixed_fraction_and_compounds():
    rows = [("2025-01-01", "2025-01-05", 2.0, 0.05), ("2025-01-10", "2025-01-15", -1.0, 0.05)]
    bk = learn.portfolio(book(rows), risk=0.01, slots=5)
    assert bk["equity"] == 1.02 * 0.99 and bk["trades"] == 2


def test_portfolio_skips_signals_when_slots_are_full_and_caps_position_size():
    rows = [("2025-01-01", "2025-02-01", 1.0, 0.01), ("2025-01-02", "2025-02-01", 1.0, 0.01)]
    bk = learn.portfolio(book(rows), risk=0.01, slots=1)
    assert bk["skipped"] == 1 and bk["trades"] == 1
    assert bk["equity"] == 1.01  # size 1/slots = 100%, 1% stop, +1R -> +1%
    capped = learn.portfolio(book(rows[:1]), risk=0.05, slots=10)  # wants 500% of equity
    assert capped["equity"] == 1 + 0.1 * 0.01 * 1.0


def test_cagr_annualises():
    assert abs(learn.cagr(1.21, "2024-01-01", "2026-01-01") - 0.1) < 1e-3


def test_portfolio_frees_a_slot_once_the_trade_exits():
    rows = [("2025-01-01", "2025-01-05", 1.0, 0.05), ("2025-01-06", "2025-01-09", 1.0, 0.05)]
    assert learn.portfolio(book(rows), slots=1)["trades"] == 2


def test_portfolio_holds_one_position_per_symbol() -> None:
    t = pd.DataFrame(
        {
            "symbol": ["X", "X", "Y"],
            "fill": ["2024-01-02", "2024-01-05", "2024-01-05"],
            "exit_date": ["2024-02-01", "2024-01-20", "2024-01-20"],
            "sl_pct": [0.05] * 3,
            "risk_pct": [0.05] * 3,
            "net_r": [1.0, 1.0, 1.0],
        }
    )
    bk = learn.portfolio(t, slots=5)
    assert (bk["trades"], bk["skipped"]) == (2, 1)


def test_portfolio_sizes_on_realised_equity_only() -> None:
    # A wins +3R but exits after B fills: B must be sized on 1.00, not 1.03
    t = pd.DataFrame(
        {
            "symbol": ["A", "B"],
            "fill": ["2024-01-02", "2024-01-03"],
            "exit_date": ["2024-03-01", "2024-01-10"],
            "sl_pct": [0.05, 0.05],
            "risk_pct": [0.05, 0.05],
            "net_r": [3.0, -1.0],
        }
    )
    bk = learn.portfolio(t, risk=0.01, slots=5)
    assert bk["equity"] == pytest.approx(1 - 0.01 + 0.03)  # additive: both sized on 1.00
    assert bk["max_dd"] == pytest.approx(0.01)


def test_net_r_charges_cost_on_the_real_risk() -> None:
    t = pd.DataFrame({"r": [1.0], "sl_pct": [0.05], "risk_pct": [0.0865]})
    assert learn.net_r(t).iloc[0] == pytest.approx(1 - learn.COST / 0.0865)


def test_portfolio_curve_has_one_point_per_exit_day() -> None:
    rows = [("2025-01-01", "2025-01-05", 2.0, 0.05), ("2025-01-02", "2025-01-05", 1.0, 0.05),
            ("2025-01-06", "2025-01-09", -1.0, 0.05)]  # fmt: skip
    bk = learn.portfolio(book(rows), risk=0.01, slots=5)
    assert [d for d, _ in bk["curve"]] == ["2025-01-05", "2025-01-09"]
    assert bk["curve"][0][1] == 1 + 0.02 + 0.01
    assert bk["curve"][-1][1] == bk["equity"]
