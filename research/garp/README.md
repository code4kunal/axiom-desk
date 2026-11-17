# GARP screen + relaxed dip, hold long (NSE, 2020-06 to 2026-11)

Pre-registered 2026-11-17, before any fundamentals were fetched or any result seen.

## Data
- Fundamentals: Screener.in company pages (user-approved route, 2026-11-17). Consolidated, else standalone.
  Annual P&L from FY2015 (12 years); quarterly only from about Sep 2023 (13 quarters).
- Prices: `nse_all` cache of `research/strong-stock-backtest` (yfinance, every NSE EQ stock listed today).
- Universe: 1639 tickers whose 20-day median traded value reached Rs 2 cr at least once since 2020.
- No filing dates. Assumed public: fiscal year 60 days after it ends, quarter 45 days after it ends.

## Screen (month-end, PIT)
| User rule | Implementation |
|---|---|
| Market cap > 1000 cr | close x shares; shares = latest FY net profit / EPS |
| Sales > 1000 cr | TTM sales when 4 public quarters exist, else latest FY sales |
| PEG 0..2 | P/E (price / TTM-or-FY EPS) / (3Y EPS CAGR x 100) |
| Sales growth > 15 | TTM vs TTM a year earlier when 8 quarters exist, else latest FY vs prior FY |
| Sales growth 3Y, 5Y > 15 | latest public FY vs FY-3 / FY-5, CAGR |
| EPS growth 3Y, 5Y > 15 | same, EPS; base EPS <= 0 fails |
| Expected qtr NP > NP 3 qtrs back | latest public quarter NP > NP 3 quarters before it; before quarterly data, latest FY NP > prior FY NP |

"Sales" = the first row of Screener's P&L table (Sales, or Revenue for banks/NBFCs).

## Technical (relaxed) and holding
- Entry: passes the latest month-end screen, close > SMA200, RSI(14) crosses below 50 on day t; buy next open.
- Exit: fails a later month-end screen, or two closes in a row below SMA200; sell next open. No time stop, no ATR stop.
- Book: max 20 positions at 5% of equity, cash only, NSE costs and 10 bp slippage (`dip.portfolio`), best RS first.

## Windows and gate
- "Dev" 2020-06-30 to 2023-12-31, "holdout" 2024-01-01 to 2026-11-13. Holdout opened only if dev passes.
- Gate: position win > 80%, CAGR > 20% and >= 2x NIFTYBEES CAGR, Calmar >= 1.75, L/M/S mix.
- One variant. Running total of variants in this research: ~141.

## Known biases
Survivorship (today's listings only); assumed reporting lags; Screener restated numbers (not as-first-reported);
EPS from Screener may not be split-adjusted the same way as yfinance prices; 6.4-year sample.

## Result (dev 2020-06-30 to 2023-12-31, 1639 stocks parsed, 0 fetch misses) - FAILS gate
Passers per month: median 40 (11-75). 101 trades, position win 30.7%, avg win +40.1%, avg loss -5.9%, PF 2.61.
CAGR 25.4% vs NIFTYBEES 25.1% (1.01x), max DD -15.6% vs -16.1%, Calmar 1.63 vs 1.56, Sharpe 2.13.
Exposure 51%, avg hold 86 days. Exits: 79 two closes < SMA200, 22 screen fail. Mix L 29 / M 28 / S 29 / micro 15.
Gate: win 30.7 (<80) FAIL; CAGR 25.4 > 20 but 1.01x Nifty (<2x) FAIL; Calmar 1.63 (<1.75) FAIL; mix PASS.
Holdout not opened (pre-registered rule). Interim run on 651 stocks: CAGR 15.7, win 26.9, DD -7.6.
