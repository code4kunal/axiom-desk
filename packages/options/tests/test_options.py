import math

import pytest
from axiom_options.book import aggregate, future_leg, option_leg
from axiom_options.guards import AlertBook, Breach, Limits, check
from axiom_options.positioning import biggest_moves, classify
from axiom_options.vol import realized_vol, vrp

LIM = Limits(max_loss=10_000, max_abs_delta=100, max_abs_gamma=2)


def test_realized_vol_by_hand() -> None:
    closes = [100.0, 101.0, 99.0, 102.0]
    r = [math.log(101 / 100), math.log(99 / 101), math.log(102 / 99)]
    m = sum(r) / 3
    expected = math.sqrt(sum((x - m) ** 2 for x in r) / 2 * 252)
    assert realized_vol(closes, window=3) == pytest.approx(expected, rel=1e-12)
    assert realized_vol([5.0, *closes], window=3) == pytest.approx(
        expected, rel=1e-12
    )  # uses the tail only
    with pytest.raises(ValueError):
        realized_vol(closes, window=20)
    assert vrp(0.14, 0.11) == pytest.approx(0.03)


@pytest.mark.parametrize(
    ("dp", "doi", "label"),
    [
        (1, 1, "long build-up"),
        (-1, 1, "short build-up"),
        (1, -1, "short covering"),
        (-1, -1, "long unwinding"),
        (1, 0, "no change"),
    ],
)
def test_classify(dp: float, doi: float, label: str) -> None:
    assert classify(dp, doi) == label


def test_biggest_moves_keeps_strikes_near_spot_or_yours() -> None:
    rows = [
        (24000.0, "PE", 500.0, 100.0, 10.0, 12.0),  # near spot: +400, price down
        (24500.0, "CE", 50.0, 900.0, 5.0, 3.0),  # far from spot, near user strike: -850
        (26000.0, "CE", 9999.0, 0.0, 1.0, 1.0),  # far from both: ignored
    ]
    moves = biggest_moves(rows, spot=24020.0, user_strikes={24550.0}, step=50.0)
    assert [(m.strike, m.oi_change, m.label, m.near) for m in moves] == [
        (24500.0, -850.0, "short covering", "yours"),
        (24000.0, 400.0, "short build-up", "spot"),
    ]


def test_book_units() -> None:
    put = option_leg("p", -75, -0.3, 0.001, 20.0, -365.0)
    book = aggregate([put, future_leg("f", 50)])
    assert (put.delta, put.gamma, put.vega, put.theta) == pytest.approx((22.5, -0.075, -15.0, 75.0))
    assert book.delta == pytest.approx(72.5) and book.blind_legs == ()


def test_check_each_guard() -> None:
    assert check("N", -9_999, 99, 1.9, -5, 0.01, (), LIM) == []
    got = check("N", -10_001, -101, 2.1, -5, -0.02, ("leg",), LIM)
    assert [b.guard for b in got] == ["max_loss", "delta", "gamma", "vrp_negative", "guard_blind"]
    assert check("N", 0, 0, 0, +5, -0.02, (), LIM) == []  # long vega: negative VRP is not a guard


def b(value: float, guard: str = "delta", scope: str = "N") -> Breach:
    return Breach(guard, scope, value, 100, f"{guard} {value}")


def test_alert_book_notifies_on_transitions_only() -> None:
    book = AlertBook(1.5)
    first = book.update([b(120)], {"N"})
    assert [(a.kind, a.text.startswith("NOT BACKTESTED")) for a in first] == [("opened", True)]
    assert book.update([b(130)], {"N"}) == []  # holds: no repeat
    assert [a.kind for a in book.update([b(180)], {"N"})] == ["escalated"]  # 180 >= 1.5 x 120
    assert book.update([b(200)], {"N"}) == []  # below 1.5 x 180
    assert book.update([], {"OTHER"}) == []  # scope not checked this tick: stays active
    assert book.active() == [("delta", "N")]
    assert [a.kind for a in book.update([], {"N"})] == ["cleared"]
    assert book.active() == []
