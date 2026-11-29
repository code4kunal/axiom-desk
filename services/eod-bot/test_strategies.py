import pandas as pd
import strategies as st


def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "signal": ["d1", "d1", "d1", "d1", "d2"],
            "symbol": ["A", "A", "B", "C", "D"],
            "screener": ["s1", "s2", "s1", "s1", "s1"],
            "mode": ["m"] * 5,
            "confluence": [2, 2, 1, 1, 1],
            "rs_5": [0.5, 0.5, 0.9, 0.95, 0.1],
            "rs_21": [0.5, 0.5, 0.9, 0.95, 0.1],
            "rs_rank": [0.5, 0.5, 0.9, 0.95, 0.1],
            "nifty_ext50": [0.02, 0.02, 0.02, 0.02, -0.01],
            "nifty_sma20_up": [1.0, 1.0, 1.0, 0.0, 1.0],
            "t2108": [55.0, 55.0, 55.0, 55.0, 55.0],
        }
    )


def test_top_n_prefers_confluence_then_rs_and_never_doubles_a_symbol() -> None:
    picked = st.top_n(frame(), 2)
    assert picked[picked["signal"] == "d1"]["symbol"].tolist() == ["A", "C"]
    assert picked[picked["signal"] == "d2"]["symbol"].tolist() == ["D"]


def test_timing_needs_all_three_conditions() -> None:
    f = frame()
    assert st.timing_ok(f).tolist() == [True, True, True, False, False]
    assert not st.timing_ok(f.assign(t2108=39.9)).any()


def test_select_applies_every_filter_of_the_book() -> None:
    book: st.Strategy = {"mode": "m", "screeners": ("s1",), "timing": True, "top": 1}
    assert st.select(frame(), book)["symbol"].tolist() == ["A"]
