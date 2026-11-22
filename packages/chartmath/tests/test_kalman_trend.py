import csv
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest
from axiom_chartmath.bars import IST, Bar
from axiom_chartmath.indicators import REGISTRY, compute, stream
from axiom_chartmath.indicators.trend import kalman_line

GOLDEN = Path(__file__).parents[3] / "specs" / "quant" / "golden" / "indicators"


def bars_of(closes: list[float]) -> list[Bar]:
    start = datetime.combine(date(2026, 1, 1), time(9, 15), IST)
    return [Bar(start + timedelta(days=i), c, c, c, c, 1000.0) for i, c in enumerate(closes)]


def test_first_recursion_values_match_hand_derivation() -> None:
    # L=50: R = 0.5, Q = 0.002, P0 = 1; closes 100, 101, 103.
    # Bar 0: K = 1/1.5, P = (1/3)*1 + 0.002 = 0.335333..; no estimate yet, seeded from close 100.
    # Bar 1: K = 0.335333/0.835333 = 503/1253 = 0.4014366; est = 100 + 0.4014366*1 = 100.4014366;
    #        P = (750/1253)*0.335333 + 0.002 = 0.2027183.
    # Bar 2: K = 0.2027183/0.7027183 = 0.2884773; est = 100.4014366 + 0.2884773*2.5985634
    #        = 101.1510631.
    line = kalman_line(50)
    assert line.send(100.0) is None
    assert line.send(101.0) == pytest.approx(100.4014366, abs=1e-7)
    assert line.send(103.0) == pytest.approx(101.1510631, abs=1e-7)


@pytest.mark.parametrize(("length", "gain"), [(50, 0.0613), (150, 0.0209)])
def test_steady_state_gain(length: int, gain: float) -> None:
    # On a constant series the estimate sits on the price, so one step of size 1 moves it by
    # exactly the gain the filter has settled on.
    out = compute("kalman_trend", bars_of([100.0] * 2000 + [101.0]))
    key = "fast" if length == 50 else "slow"
    last, before = out[key][-1], out[key][-2]
    assert before == pytest.approx(100.0)
    assert last is not None
    assert round(last - 100.0, 4) == gain


def test_trend_flag_goes_up_then_down_once() -> None:
    closes = [100.0 + i for i in range(600)] + [699.0 - i for i in range(600)]
    flags = compute("kalman_trend", bars_of(closes))["trend_up"][300:]
    assert None not in flags
    ups = flags.count(1.0)
    assert 0 < ups < len(flags)
    assert flags == [1.0] * ups + [0.0] * (len(flags) - ups)


def test_incremental_last_bar_equals_recompute() -> None:
    closes = [100 + (i * 7) % 13 - i / 9 for i in range(400)]
    bars = bars_of(closes)
    live = stream("kalman_trend")
    steps = [live.send(bar) for bar in bars]
    step = steps[-1]
    assert step == {k: v[-1] for k, v in compute("kalman_trend", bars).items()}


def test_declared_warmup_is_twice_each_length() -> None:
    warmup = REGISTRY["kalman_trend"].warmup
    assert warmup is not None
    assert warmup({"fast": 50, "slow": 150}) == {"fast": 100, "slow": 300, "trend_up": 300}


def textbook(closes: list[float], length: int) -> list[float | None]:
    r, q, p = 0.01 * length, 0.1 / length, 1.0
    est = closes[0]
    out: list[float | None] = [None]
    for i, c in enumerate(closes):
        k = p / (p + r)
        if i:
            est += k * (c - est)
            out.append(est)
        p = (1 - k) * p + q
    return out


@pytest.mark.golden
def test_golden_matches_an_independent_textbook_loop() -> None:
    g = json.loads((GOLDEN / "kalman_trend.json").read_text())
    assert g["bars"] == "bars.csv"
    with (GOLDEN / "bars.csv").open() as f:
        closes = [float(r["close"]) for r in csv.DictReader(f)]
    fast, slow = textbook(closes, 50), textbook(closes, 150)
    for i in range(len(closes)):
        for key, line, start in (("fast", fast, 100), ("slow", slow, 300)):
            want, got = line[i], g["outputs"][key][i]
            assert (got is None) == (i < start)
            if got is not None:
                assert want is not None
                assert got == pytest.approx(want, rel=1e-9)
        flag = g["outputs"]["trend_up"][i]
        assert (flag is None) == (i < 300)
        f, s = fast[i], slow[i]
        if flag is not None:
            assert f is not None
            assert s is not None
            assert flag == (1.0 if f > s else 0.0)
