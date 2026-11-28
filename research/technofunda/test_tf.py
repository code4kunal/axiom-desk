import numpy as np
import pandas as pd
import tf


def world(n=300):
    """Five names: A..D trend up, E falls; NIFTYBEES up then flat-down at the end."""
    d = pd.bdate_range("2021-01-01", periods=n)
    up = np.linspace(100, 200, n)
    c = pd.DataFrame(
        {"A": up, "B": up * 1.1, "C": up * 0.9, "D": up * 1.2, "E": up[::-1].copy()}, index=d
    )
    rs = pd.DataFrame({"A": 0.9, "B": 0.95, "C": 0.5, "D": 0.8, "E": 0.99}, index=d)
    ok = c > 0
    ok["D"] = False  # illiquid
    bench = pd.Series(np.linspace(100, 150, n), index=d)
    P = {"c": c, "rs_rank": rs, "ok": ok, "bench": bench}
    panel = pd.DataFrame(True, index=[d[-1]], columns=c.columns)
    panel["C"] = False  # fails GARP
    return P, panel, tf.frames(P), d


def test_picks_filters_sorts_and_caps():
    P, panel, F, d = world()
    sd = d[-1]
    # G: every liquid passer, 1/N (A, B, E)
    assert tf.picks("G", sd, P, panel, F) == {"A": 1 / 3, "B": 1 / 3, "E": 1 / 3}
    # TF: E is below SMA200, C fails GARP, D illiquid -> B, A at 1/10 each
    assert tf.picks("TF", sd, P, panel, F) == {"B": 0.1, "A": 0.1}
    assert list(tf.picks("TF", sd, P, panel, F)) == ["B", "A"]  # highest RS first
    assert tf.picks("TFKN", sd, P, panel, F) == {"B": 0.1, "A": 0.1}
    P["rs_rank"]["A"] = 0.69
    assert tf.picks("TF", sd, P, panel, F) == {"B": 0.1}
    assert tf.picks("TF", d[-2], P, panel, F) == {}  # not a screen date


def test_gate_and_month_high():
    P, panel, F, d = world()
    sd = d[-1]
    F["kn"][sd] = False
    assert tf.picks("TFKN", sd, P, panel, F) == {} == tf.picks("TFHKN", sd, P, panel, F)
    assert tf.picks("TF", sd, P, panel, F) != {}
    F["kn"][sd] = True
    assert tf.picks("TFHKN", sd, P, panel, F) == {"B": 0.1, "A": 0.1}  # E never at a 126-day high
    P2, _, _, d2 = world()
    P2["c"].loc[d2[-10] :, "B"] = P2["c"].at[d2[-11], "B"] * 0.9  # B tops out mid-month, then falls
    F2 = tf.frames(P2)
    same_month = d2[-11].month == d2[-1].month
    assert bool(F2["month_high"].at[d2[-1], "B"]) == same_month
    assert not F2["month_high"].at[d2[-1], "E"]


def test_stops_weekly_sma200_and_gate():
    P, _, F, _d = world()
    assert tf.stops("G", P, F) is None
    s = tf.stops("TF", P, F)
    we = F["week_end"].to_numpy()
    below = (P["c"]["E"] < F["sma200"]["E"]).to_numpy()
    assert below.any() and np.array_equal(s["E"].to_numpy(), below & we)  # E: weekly closes only
    assert not s[["A", "B", "C", "D"]].to_numpy().any()
    F["kn"][:] = False
    g = tf.stops("TFKN", P, F)
    assert np.array_equal(g["A"].to_numpy(), we)  # gate down: everything flagged at week ends
    assert np.array_equal(tf.stops("TFHKN", P, F)["A"].to_numpy(), we)
    assert not tf.stops("TF", P, F)["A"].any()  # the gate is not in TF


def test_week_end_marks_last_session_of_each_week():
    _, _, F, d = world(12)
    we = F["week_end"]
    assert list(we.index[we]) == [x for x in d if x.weekday() == 4] + (
        [d[-1]] if d[-1].weekday() != 4 else []
    )


def test_sma200_and_twenty_name_cap():
    P, _, F, d = world()
    assert np.isnan(F["sma200"].at[d[198], "A"])
    assert np.isclose(F["sma200"].at[d[-1], "A"], P["c"]["A"].iloc[-200:].mean())
    cols = [f"N{i:02d}" for i in range(25)]
    up = np.linspace(100, 200, len(d))
    c = pd.DataFrame({k: up for k in cols}, index=d)
    rs = pd.DataFrame({k: 0.7 + i / 100 for i, k in enumerate(cols)}, index=d)
    P = {"c": c, "rs_rank": rs, "ok": c > 0, "bench": pd.Series(up, index=d)}
    panel = pd.DataFrame(True, index=[d[-1]], columns=cols)
    w = tf.picks("TF", d[-1], P, panel, tf.frames(P))
    assert len(w) == 20 and set(w) == set(cols[5:]) and all(v == 1 / 20 for v in w.values())
