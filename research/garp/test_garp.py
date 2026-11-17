import garp
import pandas as pd


def table(sec, heads, rows):
    th = "".join(f"<th>{h}</th>" for h in ["", *heads])
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in [name, *vals]) + "</tr>" for name, vals in rows
    )
    return f'<section id="{sec}"><table><thead><tr>{th}</tr></thead>' + (
        f"<tbody>{body}</tbody></table></section>"
    )


def page(years, sales, np_, eps, qs=(), qsales=(), qnp=()):
    a = table(
        "profit-loss",
        [f"Mar {y}" for y in years] + ["TTM"],
        [("Sales +", [*sales, 0]), ("Net Profit +", [*np_, 0]), ("EPS in Rs", [*eps, 0])],
    )
    q = table(
        "quarters",
        list(qs),
        [("Sales +", list(qsales)), ("Net Profit +", list(qnp)), ("EPS in Rs", [1] * len(qs))],
    )
    return a + q


NP = [100 * 1.25**i for i in range(7)]  # FY2015..FY2021, Rs crore, 25% a year
SALES = [1000 * 1.2**i for i in range(7)]  # 20% a year


def grower(split_at=None):
    shares = [10.0 if split_at is None or i < split_at else 50.0 for i in range(7)]
    eps = [n / s for n, s in zip(NP, shares, strict=True)]
    return garp.parse(
        page(
            range(2015, 2022),
            [f"{x:,.2f}" for x in SALES],
            [f"{x:.4f}" for x in NP],
            [f"{x:.6f}" for x in eps],
        )
    )


def test_parse_drops_ttm_and_sets_lag():
    d = grower()
    assert list(d["A"].index.year) == list(range(2015, 2022))
    assert d["A"].avail.iloc[-1] == pd.Timestamp("2021-03-31") + pd.Timedelta(days=60)


def test_split_adjust_removes_5x_jump():
    a = grower(split_at=4)["A"]
    assert abs(a.eps_adj.iloc[-1] / a.eps_adj.iloc[0] - 1.25**6) < 1e-6
    assert abs(a.eps.iloc[-1] / a.eps.iloc[0] - 1.25**6 / 5) < 1e-6  # raw EPS is distorted


def test_no_lookahead_before_lag():
    d = grower()
    assert garp.screen_row(pd.Timestamp("2020-05-29"), d["A"], d["Q"], 100.0) is None  # 5 FYs
    pre = garp.screen_row(pd.Timestamp("2021-05-29"), d["A"], d["Q"], 100.0)
    post = garp.screen_row(pd.Timestamp("2021-05-30"), d["A"], d["Q"], 100.0)
    assert abs(pre["mcap"] / 1000.0 - 1) < 1e-6  # FY2020 shares (10 per Rs crore of eps) used
    assert abs(post["e5"] - 0.25) < 1e-6 and abs(post["s5"] - 0.20) < 1e-6


def test_peg_mcap_and_pass():
    d = grower()
    eps = NP[6] / 10
    r = garp.screen_row(pd.Timestamp("2021-07-01"), d["A"], d["Q"], 30 * eps)
    assert abs(r["mcap"] / (300 * eps) - 1) < 1e-6  # price x shares, shares = np*1e7/eps
    assert abs(r["peg"] - 30 / 25) < 1e-6
    assert r["pass"]
    small = garp.screen_row(pd.Timestamp("2021-07-01"), d["A"], d["Q"], 1.0)
    assert not small["pass"]  # PE 0.1 -> PEG < 2, but mcap 10 cr fails 1000


def test_quarter_rule_compares_three_back():
    d = grower()
    qs = ["Jun 2021", "Sep 2021", "Dec 2021", "Mar 2022"]
    q = garp.parse(page([2015], ["1"], ["1"], ["1"], qs, ["400"] * 4, ["50", "10", "10", "40"]))
    r = garp.screen_row(pd.Timestamp("2022-06-01"), d["A"], q["Q"], 1e6)
    assert r["qtr"] is False  # 40 < 50
    assert r["sales"] == 1600  # TTM from four public quarters


def test_ttm_growth_from_zero_base_fails():
    d = grower()
    qs = [f"{m} {y}" for y in (2020, 2021) for m in ("Mar", "Jun", "Sep", "Dec")]
    q = garp.parse(page([2015], ["1"], ["1"], ["1"], qs, ["0"] * 4 + ["400"] * 4, ["10"] * 8))
    r = garp.screen_row(pd.Timestamp("2022-03-01"), d["A"], q["Q"], 1e6)
    assert not r["g1"] > 0.15
