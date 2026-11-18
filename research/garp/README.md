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

## Variant 2: screen only (pre-registered 2026-11-17, after variant 1's dev result, before this run)
Question: does the GARP screen itself beat the Nifty, with the dip/SMA200 timing removed?
- Each month-end: every stock that passes the screen and is liquid (Rs 2 cr 20-day median traded value), equal weight.
- Rebalanced at the next session's open (`rotation.backtest` with `targets`), NSE costs + 10 bp slippage, no regime filter, no cash sleeve.
- Window: dev 2020-07-01 (first rebalance off the 2020-06-30 screen) to 2023-12-31. Holdout stays closed unless it passes.
- Read: beats NIFTYBEES CAGR and Calmar clearly -> the screen has an edge and variant 1's timing wastes it; otherwise GARP is dropped.
- Variant ~142 of this research.

## Variant 2 result (dev 2020-07-01 to 2023-12-31) - fails gate, but beats the Nifty
Screen-only book: CAGR 41.7% vs NIFTYBEES 24.6% (1.69x), max DD -23.2% vs -16.1%, Calmar 1.80 vs 1.53, Sharpe 1.88,
position win 56.0%, month win 68.3%. Names held: median 40 (11-75). Gate: Calmar PASS, 2x FAIL (1.69x), win FAIL.
Read: the screen picks winners; variant 1's dip/SMA200 timing threw most of it away.
Fix in the same run: TTM sales growth from a zero prior-year base was +inf and passed; now fails (test added). Variant 1 rerun unchanged (25.41%).

## Variant 3: GARP basket driven by the regime ladder (pre-registered 2026-11-17, before the run)
Combines this thread with research/strong-stock-backtest (refine.py ladder, sector.py asset_trend), both unchanged.
G = variant 2 book (all liquid GARP passers, equal weight). atrend = sector.py asset_trend (NIFTYBEES, JUNIORBEES, gold,
gilt, Nasdaq 100, S&P 500; each 1/6 while above its SMA200, else liquid). Regime from refine.regime_label on the signal day.
- garp_regime: R1 calm bull -> G; R2 mixed bull -> 50% G + 50% atrend; R3 calm bear -> atrend; R4 stressed bear -> gold/gilt trend.
- garp_half: 50% G + 50% atrend every month (control).
Sector rotation is not used: sector filters cost ~15 CAGR pts and sector-trend defence lost to asset_trend (ATTEMPTS.md).
Dev 2020-07-01 to 2023-12-31. Gate per window: Calmar >= 1.75 and CAGR >= 2x NIFTYBEES; position win reported.
2024-26 opened only for a dev passer; it was already inspected for regime rules, so even a pass there needs paper trading.
Variants ~171-172 across both threads.

## Variant 3 result (dev 2020-07-01 to 2023-12-31) - 0/2 pass
CAGR / max DD / Calmar / position win (NIFTYBEES CAGR 24.6, 2x = 49.3):
 garp_regime 32.9 / -19.8 / 1.66 / 56.2    garp_half 26.7 / -15.9 / 1.68 / 57.9
 garp_only   41.7 / -23.2 / 1.80 / 56.0    asset_only 12.4 / -10.8 / 1.15 / 66.5
Regime months: R1 25, R2 10, R3 1, R4 6. The ladder and the blend cut CAGR more than DD: lower Calmar than G alone.
Read: in dev the regime layer adds no edge to the GARP basket (same as momentum books in refine.py). G alone is the best book,
but no out-of-sample window is clean: 2010-15 has no Screener 5-year growth; 2024-26 was inspected month by month.

## Holdout run (user: "Open 2024-26 once"), pre-registered 2026-11-17 before the run
Single candidate: garp_only (variant 2), code and rules frozen as committed after variant 3 (no edit to garp.py/screen_targets).
Window 2024-01-01 (rebalance off the 2023-12-29 screen) to 2026-11-13. Gate: Calmar >= 1.75 and CAGR >= 2x NIFTYBEES.
Also read: CAGR and Calmar vs NIFTYBEES (edge or not). A fail is decisive; a pass still needs paper trading.
This window is opened once; no rule change after it.

## Holdout result 2024-01-01 to 2026-11-13 (opened once) - FAILS gate on Calmar; beats NIFTYBEES
garp_only: CAGR 15.9% vs NIFTYBEES 6.3% (2.50x, 2x PASS), max DD -21.0% (2024-12-11 -> 2025-03-03) vs -15.2%,
Calmar 0.76 vs 0.42 (1.75 FAIL), Sharpe 0.83 vs 0.57, position win 48.9%, month win 55.9%.
Calendar: 2024 +35.5%, 2025 +4.7%, 2026 to Nov +7.4%. Dev rerun reproduced 41.73% before the holdout ran.
Read: relative edge held out of sample (CAGR and Calmar above the Nifty in both windows); absolute gate failed.
For reference (other thread, same window): asset_only 15.7 / -8.3 / 1.89 - same CAGR at under half the drawdown.
No rule change after this run.

## Paper trading (basket.py), started 2026-11-18
Frozen rules, no change allowed: `garp` (variant 2) and `half` (50% garp + 50% asset_trend).
Run after the month's last session closes (after 15:45 IST):
    .venv/bin/python basket.py                 # refreshes Screener pages older than 25 days into cache_live/ (~1-2 h)
    .venv/bin/python basket.py --no-refresh    # reuse pages already cached
Outputs in paper/: <asof>_garp.csv and <asof>_half.csv (name, weight, price, trade_as, shares for --capital),
<asof>_screen.csv (every liquid name's screen values), log.csv (each basket's close-to-close return vs NIFTYBEES).
Guards: drops sessions yfinance left mostly empty and today's bar before the close; exits without writing if more than
2% of stocks have no price in the last 5 sessions (yfinance rate limits drop tickers silently).
sp500 is a signal series (S&P 500 x USDINR), not a tradable price: hold it through an S&P 500 index fund.
First basket: as of 2026-11-16, 1,115 liquid names, 69 picks. Check vs the backtest's 2026-11-13 screen: 50 shared;
all 40 differences trace to the Sep-2026 quarter turning public on 2026-11-14 (qtr / TTM growth) or PEG crossing 2.
Needs the strong-stock engine at $SSB (refine, fetch_assets, run) and data/indices/EQUITY_L.csv there.
