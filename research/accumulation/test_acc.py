import acc
import numpy as np
import pytest

T = 390  # breakout bar


def stock(vol_at="bottom", fall=True, new_low=False, wide=False, after=None):
    """Flat at 160, slide to ~105, 60-bar base 100-110, breakout to 118 at T, then a steady rise."""
    pre = np.r_[np.full(250, 160.0), np.linspace(160, 106, 80)] if fall else np.full(330, 106.0)
    base = np.tile([101.0, 101.6, 110.0, 104.0], 15)  # down to the low, small up, rally, fade
    base[10] = 100.0  # the base low is old
    if wide:
        base[20] = 140.0
    if new_low:
        base[-3] = 97.0
    post = np.linspace(118, 150, 131) if after is None else after
    c = np.r_[pre, base, post]
    h, lo, o = c + 1, c - 1, c.copy()
    v = np.full(len(c), 1e5)
    b = slice(330, 390)
    heavy = base == (101.6 if vol_at == "bottom" else 110.0)  # both are up closes
    v[b] = np.where(heavy, 9e5, 1e5)
    return o, h, lo, c, v, np.ones(len(c), bool)


def test_event_numbers_and_outcomes():
    o, h, lo, c, v, ok = stock()
    ev = acc.events(o, h, lo, c, v, ok)
    assert [e["t"] for e in ev] == [T]
    e = ev[0]
    assert e["poc_pos"] <= 0.40 and e["acc"]
    s = slice(T - 60, T)
    chg = np.diff(np.r_[c[T - 61], c[s]])
    assert np.isclose(e["updown"], v[s][chg > 0].sum() / v[s][chg < 0].sum())
    assert np.isclose(e["ret120"], c[T + 120] / o[T + 1] - 1 - 0.0045)
    assert np.isclose(e["ret20"], c[T + 20] / o[T + 1] - 1 - 0.0045)
    assert e["real"] == (e["ret120"] >= 0.20) and not e["false"]
    assert np.isclose(e["vol_ratio"], v[T - 60 : T].mean() / v[T - 120 : T - 60].mean())


def test_volume_at_top_is_not_acc():
    e = acc.events(*stock(vol_at="top"))[0]
    assert e["poc_pos"] > 0.6 and e["updown"] >= 1.2 and not e["acc"]  # heavy up days, at the top


@pytest.mark.parametrize("kw", [dict(fall=False), dict(new_low=True), dict(wide=True)])
def test_no_event_without_fall_or_with_fresh_low_or_wide_range(kw):
    assert acc.events(*stock(**kw)) == []


def test_false_bottom_and_spacing():
    after = np.r_[
        np.linspace(118, 95, 60), np.full(71, 95.0)
    ]  # breaks out, then below the base low
    e = acc.events(*stock(after=after))[0]
    assert e["false"] and not e["real"] and e["ret120"] < 0
    o, h, lo, c, v, ok = stock()
    ok[T] = False
    assert all(x["t"] != T for x in acc.events(o, h, lo, c, v, ok))


def test_verdict_rule():
    import pandas as pd

    rng = np.random.default_rng(1)
    a = pd.DataFrame(dict(acc=True, ret120=rng.normal(0.10, 0.05, 300), real=rng.random(300) < 0.4))
    b = pd.DataFrame(
        dict(acc=False, ret120=rng.normal(0.02, 0.05, 300), real=rng.random(300) < 0.2)
    )
    assert acc.verdict(pd.concat([a, b]))["passed"]
    b2 = b.assign(ret120=b.ret120 + 0.06)  # 2 pt gap: below the 3 pt bar
    assert not acc.verdict(pd.concat([a, b2]))["passed"]
    b3 = b.assign(real=True)  # NON has more real bottoms
    assert not acc.verdict(pd.concat([a, b3]))["passed"]
