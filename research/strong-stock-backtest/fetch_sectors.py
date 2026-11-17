"""NSE sector indices and their sector ETFs -> data/sectors.csv.

Columns per sector key: {key}_idx (price index close, yfinance; the backtest trades this level),
{key}_etf (1 once the sector ETF has quoted for 20 sessions), {key}_tv (ETF 20-day median traded
value, Rs); midcap50 = Nifty Midcap 50 close (^NSEMDCP50), a risk-off trigger.
ETF prices are not traded: yfinance has bad prints in them (BANKBEES and PSUBNKBEES -90% / +899%
around the Dec 2019 split) and the thin ETFs barely track. The index is a price index (no
dividends), so returns are understated by roughly the dividend yield.
Prints an ETF-vs-index tracking check (daily-return correlation on days with both moves under
8%, annual return gap) so a wrong ticker map shows up. Tickers UNVERIFIED beyond that check.

Run: python fetch_sectors.py
"""

import numpy as np
import pandas as pd
import run
import yfinance as yf

# key: (index ticker, sector ETF or None)
SECTORS = {
    "bank": ("^NSEBANK", "BANKBEES.NS"),
    "psubank": ("^CNXPSUBANK", "PSUBNKBEES.NS"),
    "finserv": ("NIFTY_FIN_SERVICE.NS", "FINIETF.NS"),
    "it": ("^CNXIT", "ITBEES.NS"),
    "pharma": ("^CNXPHARMA", "PHARMABEES.NS"),
    "fmcg": ("^CNXFMCG", "FMCGIETF.NS"),
    "auto": ("^CNXAUTO", "AUTOBEES.NS"),
    "metal": ("^CNXMETAL", "METALIETF.NS"),
    "realty": ("^CNXREALTY", "MOREALTY.NS"),
    "energy": ("^CNXENERGY", None),
    "infra": ("^CNXINFRA", "INFRABEES.NS"),
    "pse": ("^CNXPSE", "CPSEETF.NS"),  # CPSE index != PSE index: closest listed ETF
    "consumption": ("^CNXCONSUM", "CONSUMBEES.NS"),
    "mnc": ("^CNXMNC", None),
}


def main():
    idx = [v[0] for v in SECTORS.values()]
    etf = [v[1] for v in SECTORS.values() if v[1]]
    syms = idx + etf + ["^NSEI", "^NSEMDCP50"]
    raw = yf.download(syms, start=run.START, end=run.END, auto_adjust=False, progress=False)
    cal = raw["Close"]["^NSEI"].dropna().index
    c, v = raw["Close"].reindex(cal), raw["Volume"].reindex(cal)
    out, check = {}, {}
    for k, (i, e) in SECTORS.items():
        ix = c[i].ffill()
        out[f"{k}_idx"] = ix
        if e is None or c[e].dropna().empty:  # no ETF, or not listed yet (early era)
            out[f"{k}_etf"], out[f"{k}_tv"] = 0, 0.0
            continue
        ec = c[e].ffill().where(c[e].notna().cumsum() > 0)
        out[f"{k}_etf"] = (c[e].notna().cumsum() >= 20).astype(int)
        out[f"{k}_tv"] = (c[e] * v[e]).fillna(0).rolling(20, min_periods=1).median()
        both = pd.concat([ix, ec], axis=1).dropna().pct_change().dropna()
        both = both[(both.abs() < 0.08).all(axis=1)]  # drops the bad prints
        yrs = len(both) / 252
        gap = (1 + both).prod() ** (1 / yrs) - 1 if yrs > 0.5 else pd.Series([np.nan] * 2)
        check[k] = {
            "etf": e, "from": str(ec.first_valid_index().date()),
            "ret_corr": round(both.corr().iloc[0, 1], 3),
            "etf_minus_idx_pct_pa": round(100 * (gap.iloc[1] - gap.iloc[0]), 2),
            "median_tv_cr_2016_23": round(out[f"{k}_tv"].loc["2016":"2023"].median() / 1e7, 2),
        }  # fmt: skip
    out["midcap50"] = c["^NSEMDCP50"].ffill()  # risk-off trigger, not a sector
    df = pd.DataFrame(out)
    df.index.name = "date"
    df.to_csv(run.DATA / f"sectors{run.SFX}.csv", float_format="%.4f")
    print(pd.DataFrame(check).T.to_string())
    zero = df.filter(like="_idx").pct_change() == 0
    stale = {k: int(z.groupby((~z).cumsum()).sum().max()) for k, z in zero.items()}
    print("longest run of unchanged index closes:", stale)
    a, b = df.loc[:"2016-01-04"].iloc[-1], df.loc[:"2023-12-29"].iloc[-1]
    cagr = (100 * ((b / a) ** (1 / 8) - 1)).filter(like="_idx").round(1)
    print("index CAGR % 2016-2023:", cagr.to_dict())


if __name__ == "__main__":
    main()
