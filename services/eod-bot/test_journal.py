import journal
import pandas as pd


def test_day_splits_hits_entries_exits_and_holdings():
    hits = pd.DataFrame({"date": ["2024-06-12", "2024-06-13"], "symbol": ["A", "B"]})
    trades = pd.DataFrame({
        "symbol": ["A", "B", "C", "D"],
        "fill": ["2024-06-12", "2024-06-01", "2024-06-01", "2024-06-13"],
        "exit_date": ["2024-06-20", "2024-06-12", "2024-06-30", "2024-06-14"],
    })  # fmt: skip
    d = journal.day(hits, trades, "2024-06-12")
    assert d["screener hits"]["symbol"].tolist() == ["A"]
    assert d["entered"]["symbol"].tolist() == ["A"]
    assert d["exited"]["symbol"].tolist() == ["B"]
    assert d["holding"]["symbol"].tolist() == ["C"]
