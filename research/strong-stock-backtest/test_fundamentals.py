"""Point-in-time fundamentals checks (synthetic pages, no network)."""

import pandas as pd
from fundamentals import daily_pass, growth_pass, panel, parse_annual

YEARS = ["Mar 2016", "Mar 2017", "Mar 2018", "Mar 2019", "Mar 2020"]


def _row(name, vals):
    return f"<tr><td>{name}</td>" + "".join(f"<td>{x}</td>" for x in vals) + "</tr>"


def _page(sales, np_, years=YEARS):
    th = "".join(f"<th>{y}</th>" for y in years)
    return (
        f'<section id="profit-loss"><table><thead><tr><th></th>{th}<th>TTM</th></tr></thead>'
        f"<tbody>{_row('Sales +', sales)}{_row('Net Profit +', np_)}</tbody></table></section>"
    )


def test_parse_reads_fiscal_years_and_drops_ttm():
    a = parse_annual(_page(["1,000", "1,100", "1,300", "1,600", "1,700"], [10, 12, 15, 20, 22]))
    assert list(a.index.strftime("%Y-%m-%d")) == [f"{y}-03-31" for y in range(2016, 2021)]
    assert a.loc["2019-03-31", "sales"] == 1600 and a.loc["2020-03-31", "np"] == 22


def test_growth_needs_both_3y_cagrs_above_15pct_and_profits():
    a = pd.DataFrame(
        {"sales": [100, 110, 130, 160, 160], "np": [10, 12, 15, 16, 22]},
        index=pd.to_datetime([f"{y}-03-31" for y in range(2016, 2021)]),
    )
    g = growth_pass(a)
    assert not g.iloc[:3].any()  # no 3-year-old row yet
    assert g.iloc[3]  # sales 16.9%/yr, profit 16.9%/yr
    assert not g.iloc[4]  # sales 13.3%/yr over 2017-2020 (profit 22.4% is not enough alone)
    a.loc["2016-03-31", "np"] = 0
    assert not growth_pass(a).iloc[3]  # zero profit three years earlier: growth undefined
    a.loc["2016-03-31", "np"] = -5
    assert not growth_pass(a).iloc[3]  # loss three years earlier
    a.loc["2016-03-31", "np"], a.loc["2019-03-31", "np"] = 10, 12
    assert not growth_pass(a).iloc[3]  # sales 16.9%/yr but profit only 6.3%/yr


def test_daily_pass_waits_60_days_then_goes_stale():
    a = pd.DataFrame(
        {"sales": [100, 110, 130, 160], "np": [10, 12, 15, 16]},
        index=pd.to_datetime([f"{y}-03-31" for y in range(2016, 2020)]),
    )
    cal = pd.bdate_range("2019-01-01", "2021-06-30")
    s = daily_pass(a, cal)
    assert not s.loc[:"2019-05-29"].any()  # FY2019 is public from 2019-05-30
    assert s.loc["2019-05-30":"2020-07-31"].all()
    assert not s.loc["2020-10-01":].any()  # 315 sessions later, no newer year filed


def test_panel_marks_missing_pages_false(tmp_path):
    (tmp_path / "AAA.html").write_text(_page([100, 110, 130, 160, 170], [10, 12, 15, 16, 22]))
    cal = pd.bdate_range("2019-06-03", "2019-06-07")
    p, have = panel(["AAA.NS", "BBB.NS"], cal, cache=tmp_path)
    assert have == 1 and p["AAA.NS"].all() and not p["BBB.NS"].any()
