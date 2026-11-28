import numpy as np
import pandas as pd
import ranker


def test_confluence_counts_distinct_screeners_in_the_past_window_only():
    t = pd.DataFrame({
        "symbol": ["A", "A", "A", "A", "B"],
        "screener": ["x", "y", "x", "z", "y"],
        "signal": ["2024-01-01", "2024-01-05", "2024-01-10", "2024-03-01", "2024-01-05"],
    })  # fmt: skip
    hits = t.rename(columns={"signal": "date"})
    assert ranker.confluence(hits, t).tolist() == [1.0, 2.0, 2.0, 1.0, 1.0]  # Mar-1: only z


def test_confluence_counts_unfilled_matches_and_ignores_later_ones():
    # y matched A on Jan-3 but never filled; w matches on Jan-9, after the trade's signal
    hits = pd.DataFrame({"symbol": ["A", "A", "A"], "screener": ["x", "y", "w"],
                         "date": ["2024-01-05", "2024-01-03", "2024-01-09"]})  # fmt: skip
    trade = pd.DataFrame({"symbol": ["A"], "signal": ["2024-01-05"]})
    assert ranker.confluence(hits, trade).tolist() == [2.0]


def test_ranks_are_centred_percentiles_and_missing_is_median():
    train = pd.Series([1.0, 2.0, 3.0, 4.0])
    got = ranker.ranks(train, pd.Series([0.0, 2.5, 9.0, np.nan]))
    assert got.tolist() == [-0.5, 0.0, 0.5, 0.0]


def test_model_learns_a_feature_that_predicts_r_and_takes_only_top_setups():
    rng = np.random.default_rng(0)
    n = 300
    rs = rng.uniform(0, 1, n)
    t = pd.DataFrame({"rs_rank": rs, "screener": "s", "net_r": np.where(rs > 0.7, 2.0, -1.0)})
    m = ranker.Model(t)
    assert m.weights()["rs_rank"] > 0
    test = pd.DataFrame({"rs_rank": [0.95, 0.1], "screener": "s"})
    assert m.take(test).tolist() == [True, False]
