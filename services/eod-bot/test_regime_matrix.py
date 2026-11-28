import numpy as np
import pandas as pd
import pytest
import regime_matrix as rm


def arr(*x: float) -> np.ndarray:
    return np.array(x, float)


def test_mean_rev_exits_on_first_close_above_5sma():
    # signal bar 0, buy open of bar 1 at 100; ATR 1 -> risk 2, stop 98
    o, lo, c = arr(100, 100, 101, 102), arr(99, 99.5, 100.5, 101), arr(99, 100, 101.5, 102)
    sma5 = arr(101, 101, 101, 101)
    tr = rm.mr_simulate(o, lo, c, sma5, 0, 1.0)
    assert tr is not None and tr["exit_i"] == 2 and tr["r"] == pytest.approx(0.75)


def test_mean_rev_stop_and_time_stop():
    o, lo, c = arr(100, 100, 99, 99), arr(99, 99.5, 97, 98.5), arr(99, 99.5, 98, 99)
    tr = rm.mr_simulate(o, lo, c, arr(101, 101, 101, 101), 0, 1.0)
    assert tr is not None and tr["exit_i"] == 2 and tr["r"] == pytest.approx(-1.0)
    n = rm.MR_HOLD + 5
    flat = np.full(n, 100.0)
    tr = rm.mr_simulate(flat, flat - 0.5, flat, np.full(n, 101.0), 0, 1.0)
    assert tr is not None and tr["exit_i"] - tr["fill_i"] == rm.MR_HOLD - 1 and not tr["open"]


def test_month_ends():
    d = pd.Index(["2025-01-30", "2025-01-31", "2025-02-03", "2025-02-28", "2025-03-03"])
    assert rm.month_ends(d) == [1, 3, 4]


def test_rotation_buys_the_strongest_and_charges_turnover(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(rm, "ROT_N", 1)
    monkeypatch.setattr(rm, "ROT_UNIV", 2)
    dates = pd.bdate_range("2024-01-01", periods=320).date.astype(str)
    rng = np.random.default_rng(0)
    up = 100 * np.cumprod(1.003 + rng.normal(0, 0.005, 320))
    flat = 100 * np.cumprod(1 + rng.normal(0, 0.005, 320))
    close = pd.DataFrame({"UP": up, "FLAT": flat}, index=dates)
    out = rm.rotation(close, close, close * 1e6)
    assert out, "no months traded"
    first = out[0]
    t = rm.month_ends(close.index)
    i0 = t.index(next(i for i in t if str(close.index[i]) == first["signal"]))
    a, b = t[i0], t[i0 + 1]
    want = 100 * (up[b + 1] / up[a + 1] - 1 - rm.COST)  # first month: full turnover
    assert first["r"] == pytest.approx(want)
    if len(out) > 1:  # same pick next month: no turnover cost
        a, b = t[i0 + 1], t[i0 + 2]
        assert out[1]["r"] == pytest.approx(100 * (up[b + 1] / up[a + 1] - 1))


def obs(rows: list[tuple[str, str, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["strategy", "signal", "r", "exposure"])


def test_playbook_needs_positive_train_mean_on_enough_trades():
    n = rm.MIN_TRADES
    train = [("a", "2024-01-01", 0.5, 1.0)] * n + [("a", "2024-01-01", -0.5, 0.0)] * n
    small = [("b", "2024-01-01", 2.0, 1.0)] * (n - 1)
    test_only = [("c", rm.SPLIT, 2.0, 0.6)] * n
    on = rm.playbook(rm.matrix(obs(train + small + test_only)))
    assert on == {("a", rm.BUCKET[1.0])}


def test_rotation_needs_only_six_months():
    on = rm.playbook(rm.matrix(obs([("rotation", "2024-01-31", 1.0, 0.6)] * 6)))
    assert on == {("rotation", rm.BUCKET[0.6])}


def test_judge_playbook_sits_in_cash_outside_on_regimes():
    t = obs([("a", rm.SPLIT, 1.0, 1.0), ("a", rm.SPLIT, -2.0, 0.0)])
    j = rm.judge(t, {("a", rm.BUCKET[1.0])}).set_index("run")
    assert j.loc["always", "total"] == pytest.approx(-1.0)
    assert j.loc["playbook", "total"] == pytest.approx(1.0) and j.loc["playbook", "n"] == 1


@pytest.mark.parametrize(
    "sym,fund",
    [("LIQUIDBEES", True), ("MAFANG", True), ("SBIN-RE1", True), ("AXISGOLD", True),
     ("GOLDIAM", False), ("RELIANCE", False), ("AKZOINDIA", False)],
)  # fmt: skip
def test_is_fund(sym: str, fund: bool):
    equities, etfs = {"GOLDIAM", "RELIANCE", "SBIN-RE1"}, {"LIQUIDBEES", "MAFANG"}
    assert rm.is_fund(sym, equities, etfs) is fund  # AKZOINDIA: delisted stock stays in
