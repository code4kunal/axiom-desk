"""Daily INR series for the non-equity diversifiers, on the NSE calendar -> data/assets.csv.

liquid     Nippon India Liquid Fund, Direct Growth NAV (AMFI via api.mfapi.in, scheme 118701)
gilt       ICICI Prudential Gilt Fund, Direct (scheme 120605) to 2018-05-11, then LTGILTBEES.NS,
           chained by returns
gold       GOLDBEES.NS
silver     COMEX silver futures x USDINR until SILVERBEES.NS lists (2022-02-04), then chained
nasdaq100  MON100.NS
sp500      S&P 500 price index x USDINR (stands in for the S&P 500 index funds; no dividends)
hangseng   HNGSNGBEES.NS
niftybees  NIFTYBEES.NS, juniorbees JUNIORBEES.NS (Nifty 50 / Next 50 ETFs, for the trend sleeve)
Impossible prints are removed by despike(). US-session series are lagged one NSE session:
their close prints after the Indian close.
Sources UNVERIFIED beyond the spot checks in the README.

Run: python fetch_assets.py
"""

import json
import urllib.request

import pandas as pd
import run
import yfinance as yf


def amfi(code):
    with urllib.request.urlopen(f"https://api.mfapi.in/mf/{code}", timeout=60) as r:
        rows = json.load(r)["data"]
    s = pd.Series({pd.to_datetime(x["date"], dayfirst=True): float(x["nav"]) for x in rows})
    return s.sort_index()


def chain(old, new):
    """Old series until new starts, then new's returns; levels in old's units."""
    if new.dropna().empty:  # early era: the ETF had not listed yet
        return old
    t0 = new.first_valid_index()
    old = old.loc[:t0].dropna()
    return pd.concat([old.iloc[:-1], new.loc[t0:] * old.iloc[-1] / new.loc[t0]])


def despike(df, tol=0.5):
    """Drop prints more than tol away from both the prior and the next 3-session median.

    yfinance has split artefacts: GOLDBEES, NIFTYBEES, HNGSNGBEES -90% on 2019-12-19 and back on
    2019-12-23; MON100 the same in June 2021. The right-hand window looks 3 sessions ahead, which is
    fine for removing a print that cannot be real, not for anything a signal reads.
    """
    left = df.shift(1).rolling(3, min_periods=1).median()
    right = df[::-1].shift(1).rolling(3, min_periods=1).median()[::-1]
    bad = ((df / left - 1).abs() > tol) & ((df / right - 1).abs() > tol)
    return df.where(~bad).ffill()


def main():
    syms = ["LTGILTBEES.NS", "GOLDBEES.NS", "SILVERBEES.NS", "MON100.NS", "HNGSNGBEES.NS",
            "NIFTYBEES.NS", "JUNIORBEES.NS"]  # fmt: skip
    us = ["SI=F", "^GSPC", "USDINR=X"]
    raw = yf.download(syms + us + ["^NSEI"], start=run.START, end=run.END, auto_adjust=False,
                      progress=False)["Close"]  # fmt: skip
    cal = raw["^NSEI"].dropna().index
    fx = raw["USDINR=X"].ffill()
    us_inr = {"silver_usd": raw["SI=F"] * fx, "sp500": raw["^GSPC"] * fx}
    us_inr = {k: v.ffill().shift(1).reindex(cal, method="ffill") for k, v in us_inr.items()}
    nse = raw[syms].reindex(cal).ffill()
    liq, gilt = (100851, 100369) if run.ERA else (118701, 120605)  # regular plans pre-2013
    gilt_mf = amfi(gilt).reindex(cal, method="ffill")
    out = pd.DataFrame(
        {
            "liquid": amfi(liq).reindex(cal, method="ffill"),
            "gilt": chain(gilt_mf, nse["LTGILTBEES.NS"].dropna()).reindex(cal),
            "gold": nse["GOLDBEES.NS"],
            "silver": chain(us_inr["silver_usd"], nse["SILVERBEES.NS"].dropna()).reindex(cal),
            "nasdaq100": nse["MON100.NS"],
            "sp500": us_inr["sp500"],
            "hangseng": nse["HNGSNGBEES.NS"],
            "niftybees": nse["NIFTYBEES.NS"],
            "juniorbees": nse["JUNIORBEES.NS"],
        }
    )
    out = despike(out)
    out.index.name = "date"
    out.to_csv(run.DATA / f"assets{run.SFX}.csv", float_format="%.4f")
    print(out.notna().sum().to_dict(), out.index[0].date(), out.index[-1].date())
    a, b = out.loc[:"2016-01-04"].iloc[-1], out.loc[:"2023-12-29"].iloc[-1]
    print("CAGR % 2016-2023:", (100 * ((b / a) ** (1 / 8) - 1)).round(1).to_dict())


if __name__ == "__main__":
    main()
