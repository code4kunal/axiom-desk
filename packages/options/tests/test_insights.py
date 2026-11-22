import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from axiom_options.insights import RULES, Band, InsightBook, Rule, render

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 20, 9, 15, tzinfo=IST)
RULE = {r.id: r for r in RULES}

# One sample per input name. A new rule with a new input fails here loudly, never silently.
SAMPLE: dict[str, float | str] = {
    "kalman_fast_daily": 24512.3,
    "kalman_slow_daily": 24480.1,
    "kalman_fast_5m": 24390.7,
    "kalman_slow_5m": 24402.9,
    "straddle_decay_pct": 0.3412,
    "straddle_premium": 187.4,
    "pcr_oi": 1.374,
    "max_pain_strike": 24350.0,
    "basis_points": -3.7,
    "buildup_label": "short build-up",
    "buildup_scope": "combined",
    "buildup_oi_change": 412350.0,
    "buildup_price_change": -42.5,
    "fii_net_futures_change": -23817.0,
    "dii_net_futures_change": 21455.0,
    "vrp": -0.0137,
}


def _states(rule: Rule) -> list[str]:
    return [
        str(SAMPLE[rule.label_input]) if s == "*" and rule.label_input else s
        for s in rule.templates
    ]


def _texts(rule: Rule) -> list[str]:
    inputs = {k: SAMPLE[k] for k in rule.inputs}
    return [render(rule, s, inputs, T0, prev=24150.0) for s in _states(rule)]


def _kalman_rules() -> list[Rule]:
    return [r for r in RULES if any("kalman" in i for i in r.inputs)]


def test_table_has_every_first_rule() -> None:
    assert len(RULES) == len(RULE)  # ids unique
    assert len(_kalman_rules()) == 2
    assert {r.eod for r in RULES} == {True, False}


@pytest.mark.parametrize("rule", _kalman_rules(), ids=lambda r: r.id)
def test_every_kalman_rule_says_not_backtested(rule: Rule) -> None:
    for text in _texts(rule):
        assert "not backtested" in text.lower(), text


@pytest.mark.parametrize("rule", [r for r in RULES if not r.eod], ids=lambda r: r.id)
def test_no_intraday_insight_names_institutions(rule: Rule) -> None:
    for text in _texts(rule):
        assert not re.search(r"FII|DII|institutional", text, re.IGNORECASE), text


@pytest.mark.parametrize("rule", [r for r in RULES if r.eod], ids=lambda r: r.id)
def test_end_of_day_rules_say_so_with_their_date(rule: Rule) -> None:
    for text in _texts(rule):
        assert "end-of-day" in text and "as of 2026-11-20" in text, text


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_every_sentence_carries_its_number_and_no_order_advice(rule: Rule) -> None:
    inputs = {k: SAMPLE[k] for k in rule.inputs}
    number = format(rule.value(inputs), rule.fmt)
    for text in _texts(rule):
        assert number in text, (number, text)
        assert not re.search(r"\b(buy|sell|enter|exit|order|size)\b", text, re.IGNORECASE), text


def _pcr(book: InsightBook, at: datetime, v: float) -> str | None:
    out = book.evaluate("pcr_oi", at, {"pcr_oi": v})
    return None if out is None else out.text


def test_wobble_across_one_threshold_inside_band_fires_once() -> None:
    book = InsightBook()
    gap = timedelta(minutes=20)  # beyond the hold, so only the band can stop the flapping
    pcr = RULE["pcr_oi"]
    assert pcr.band is not None
    hi, ex = pcr.band.hi_enter, pcr.band.hi_exit
    assert _pcr(book, T0, 1.0) is None  # baseline, silent
    values = [hi + 0.01, ex + 0.01, hi + 0.02, ex + 0.02, hi + 0.01, ex + 0.03]
    fired = [_pcr(book, T0 + gap * (i + 1), v) for i, v in enumerate(values)]
    assert [t is not None for t in fired] == [True, False, False, False, False, False]
    assert "1.31" in (fired[0] or "")
    assert _pcr(book, T0 + gap * 8, ex - 0.01) is not None  # a real exit does fire


def test_reverse_within_hold_is_held_then_fires_after() -> None:
    book = InsightBook()
    five = timedelta(minutes=5)
    vrp = RULE["vrp_sign"]
    assert vrp.hold == timedelta(minutes=15)
    assert book.evaluate("vrp_sign", T0, {"vrp": 0.02}) is None  # baseline positive
    first = book.evaluate("vrp_sign", T0 + five, {"vrp": -0.01})
    assert first is not None and first.state == "low"
    assert book.evaluate("vrp_sign", T0 + 2 * five, {"vrp": 0.01}) is None  # 5 min: held
    assert book.evaluate("vrp_sign", T0 + 3 * five, {"vrp": 0.012}) is None  # 10 min: held
    late = book.evaluate("vrp_sign", T0 + 4 * five, {"vrp": 0.011})  # 15 min: fires
    assert late is not None and late.state == "high" and "+1.1" in late.text
    assert book.evaluate("vrp_sign", T0 + 5 * five, {"vrp": 0.02}) is None  # no repeat


def test_held_reverse_that_reverts_never_fires() -> None:
    book = InsightBook()
    m = timedelta(minutes=5)
    book.evaluate("vrp_sign", T0, {"vrp": 0.02})
    assert book.evaluate("vrp_sign", T0 + m, {"vrp": -0.01}) is not None
    assert book.evaluate("vrp_sign", T0 + 2 * m, {"vrp": 0.01}) is None
    assert book.evaluate("vrp_sign", T0 + 3 * m, {"vrp": -0.01}) is None
    assert book.evaluate("vrp_sign", T0 + 9 * m, {"vrp": -0.02}) is None  # still the told state


def test_closed_bars_only_replay_and_missing_inputs_are_silent() -> None:
    book = InsightBook()
    book.evaluate("pcr_oi", T0, {"pcr_oi": 1.0})
    assert book.evaluate("pcr_oi", T0 + timedelta(minutes=5), {"pcr_oi": 1.5}) is not None
    assert book.evaluate("pcr_oi", T0 + timedelta(minutes=5), {"pcr_oi": 0.5}) is None  # replay
    assert book.evaluate("pcr_oi", T0, {"pcr_oi": 0.5}) is None  # older bar
    assert book.evaluate("pcr_oi", T0 + timedelta(hours=1), {"pcr_oi": None}) is None
    with pytest.raises(KeyError):
        book.evaluate("no_such_rule", T0, {})


def test_max_pain_shift_and_buildup_change() -> None:
    book = InsightBook()
    h = timedelta(hours=1)
    assert book.evaluate("max_pain_shift", T0, {"max_pain_strike": 24300.0}) is None
    assert book.evaluate("max_pain_shift", T0 + h, {"max_pain_strike": 24350.0}) is None  # < step
    moved = book.evaluate("max_pain_shift", T0 + 2 * h, {"max_pain_strike": 24400.0})
    assert moved is not None and "24,400" in moved.text and "24,300" in moved.text
    bu = {"buildup_scope": "near", "buildup_oi_change": 1e5, "buildup_price_change": 12.0}
    assert book.evaluate("buildup_change", T0, {**bu, "buildup_label": "long build-up"}) is None
    assert book.evaluate("buildup_change", T0 + h, {**bu, "buildup_label": "long build-up"}) is None
    turned = book.evaluate("buildup_change", T0 + 2 * h, {**bu, "buildup_label": "short covering"})
    assert turned is not None and "short covering" in turned.text and "proxy" in turned.text


def test_state_round_trips_through_json_with_same_next_result() -> None:
    a = InsightBook()
    m = timedelta(minutes=5)
    a.evaluate("vrp_sign", T0, {"vrp": 0.02})
    a.evaluate("vrp_sign", T0 + m, {"vrp": -0.01})
    a.evaluate("vrp_sign", T0 + 2 * m, {"vrp": 0.01})  # held, pending
    a.evaluate("max_pain_shift", T0, {"max_pain_strike": 24300.0})
    a.evaluate(
        "buildup_change",
        T0,
        {
            **{"buildup_scope": "near", "buildup_oi_change": 1.0, "buildup_price_change": 1.0},
            "buildup_label": "x",
        },
    )
    b = InsightBook.from_json(a.to_json())
    assert b.to_json() == a.to_json()
    nxt = (T0 + 4 * m, {"vrp": 0.011})
    ra, rb = a.evaluate("vrp_sign", *nxt), b.evaluate("vrp_sign", *nxt)
    assert ra is not None and ra == rb
    assert b.evaluate("vrp_sign", T0 + 2 * m, {"vrp": -0.05}) is None  # replay still blocked


def test_bands_and_holds_are_parameters() -> None:
    tight = replace(RULE["pcr_oi"], band=Band(hi_enter=1.1, hi_exit=1.05), hold=timedelta(0))
    book = InsightBook(rules=(tight,))
    book.evaluate("pcr_oi", T0, {"pcr_oi": 1.0})
    assert book.evaluate("pcr_oi", T0 + timedelta(minutes=1), {"pcr_oi": 1.12}) is not None
    with pytest.raises(ValueError):
        Band(hi_enter=1.0, hi_exit=1.2)
    with pytest.raises(ValueError):
        replace(tight, band=None)


def test_replayed_old_bar_leaves_state_untouched() -> None:
    book = InsightBook()
    m = timedelta(minutes=5)
    book.evaluate("vrp_sign", T0, {"vrp": 0.02})
    assert book.evaluate("vrp_sign", T0 + 4 * m, {"vrp": -0.02}) is not None
    before = book.to_json()
    # a restart that replays an older bar must not move the rule's state back
    assert book.evaluate("vrp_sign", T0 + m, {"vrp": 0.03}) is None
    assert book.to_json() == before


@pytest.mark.parametrize("rule", [r for r in RULES if r.eod], ids=lambda r: r.id)
def test_each_big_end_of_day_change_fires_even_after_a_big_day(rule: Rule) -> None:
    book = InsightBook()
    fired: list[float] = []
    for day, v in enumerate((0.0, 25_000.0, 30_000.0, 12_000.0, 30_000.0, -25_000.0)):
        inputs = {k: SAMPLE[k] for k in rule.inputs} | {rule.inputs[0]: v}
        out = book.evaluate(rule.id, T0 + timedelta(days=day), inputs)
        if out is not None:
            fired.append(out.value)
    assert fired == [25_000.0, 30_000.0, 30_000.0, -25_000.0]
