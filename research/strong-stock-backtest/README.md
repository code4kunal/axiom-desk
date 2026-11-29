# HVRP "strong stock" + sector rotation: daily-bar backtest

Source framework: `Acceptance_Accumulation_Sector_Rotation_Research_Framework.pdf` (10 pp; the PDF itself says "Illustrative rules, not validated investment advice"). It targets liquid NSE equities. The rules were extracted into a testable spec (the shared notes folder holds `strong-stock-spec.md`) and coded here with **no parameter tuning**. Every threshold the PDF leaves open uses the spec's pre-registered DEFAULT.

Research only. Nothing here is investment advice.

## Verdict

**The technique shows no edge on free daily data, 2016-01-01 to 2026-11-13, in either market.**

- **Spec as written (primary):** too selective to trade. India: **0 trades in 10.9 years** (495 stocks). US: **0 closed trades**, with 1 position still open on the last session. The binding filters are the reward:risk ≥ 1.5 gate (a DEFAULT, not in the PDF, and the PDF's own example trade fails it) and the RS + sector top-3 + regime gates stacked on top. See the funnel below.
- **Relaxed config:** no R:R gate, sector top 5 instead of top 3. These two changes were picked from the signal funnel counts alone, not from P&L, but they were made after the primary result was seen. India: 48 trades, 22.9% win rate, profit factor 0.96, CAGR −0.06% against 12.40% for the benchmark. US: 11 closed trades (plus 2 still open), 9.1% win rate, PF 0.31, CAGR −0.01% against 14.77%.
- **Event level:** every fillable setup counted as an equal-weight trade, with no capacity limit. India: 392 closed events, 26.3% win rate, mean net +0.71% per trade, **mean excess vs NIFTYBEES over the same holding window −0.90%**. US: 121 closed events, mean excess vs SPY −2.27%. Setups still open on the last session are left out (India 5, US 3). The setup does not beat holding the index over the same days.
- **Portfolio exposure is 0–2.5%.** With the PDF's sizing (0.5% risk per trade, max 8 positions) and so few signals, the strategy sits in cash ~97%+ of the time. That alone rules out competing with buy-and-hold, whatever the per-trade edge.

## Momentum rotation, sector and multi-asset books: negative result (2026-11-16/17)

Target set by the user: CAGR > 20% with a position win rate > 80%, later also Calmar ≥ 1.75 and CAGR at least 2× the Nifty's over the same window (2016–26: ≥ 24.8%), mixing large, mid and small caps. **Nothing meets it out of sample.** This section records the attempt so it is not repeated. All ~140 variants are listed in `ATTEMPTS.md`. Every rule was written in the module docstring before its run.

Universe: every NSE EQ stock (`EQUITY_L.csv`, 2,403 with data), ₹2 cr median traded value, sized each day by traded-value rank (L = top 100, M = 101–250, S = 251–500). Monthly rebalance, signal at the prior close. Full window 2016-01 → 2026-11-13. The holdout (2024 on) counts only for `combo` and `lms|sectsafe`, which were named before the run.

| Book | CAGR | Max DD | Calmar | 2016–23 CAGR / DD | 2024–26 CAGR / DD | Position win |
|---|---|---|---|---|---|---|
| Momentum top 20, sector-trend when Nifty < 200-day SMA (`lms\|sectsafe`) | 17.5% | −36.1% | 0.49 | 26.3% / −36.1% | **−4.0% / −34.2%** | 51.8% |
| ⅓ momentum (as above) + ⅓ low-vol 30 + ⅓ asset trend (`combo`) | 14.4% | −19.5% | 0.74 | 17.6% / −19.5% | **5.9% / −12.2%** | 55.9% |
| Asset trend: NIFTYBEES, JUNIORBEES, gold, gilt, Nasdaq 100, S&P 500, each above its 200-day SMA | 11.9% | −10.8% | 1.10 | 10.6% / −10.8% | 15.7% / −8.3% | 67.5% |
| NIFTYBEES | 12.4% | −36.3% | 0.34 | 14.6% / −36.3% | 6.3% / −15.2% | |

- **Momentum's 2016–23 edge did not survive 2024–26.** Every momentum book lost at least 20 CAGR points in the holdout.
- **Position win rates are 51–68% in every book.** Momentum earns from a few large winners, so an 80% position win rate is not reachable with it.
- **Survivorship from today's index lists is worth about 9 CAGR points** (rotation on today's Nifty 500: 31.1%; on the whole market: 21.8%, dev).
- **Ranking sectors adds nothing.** Top-3 sector rotation (14.7%) ≈ equal weight of all 14 sectors (14.9%) ≈ Nifty (14.6%). Restricting stocks to the top 3 sectors costs about 15 CAGR points. A sector trend gate halves drawdown.
- **Risk-off triggers miss the 2018–19 midcap bear.** Nifty 50, Midcap 50 and breadth rules all switched in and out during it, and a 6-month-momentum "defensive" basket picked foreign equity just before Dec 2018.
- **Sector ETFs were mostly not investable before 2020.** At ₹2 cr/day only CPSEETF and BANKBEES qualified, and that version made 6.3% CAGR.

Files: `rotation.py` (monthly momentum engine), `sector.py` (sector, factor and asset books; `python sector.py full`), `dip.py` / `dip_mix.py` (RSI dip-buy), `fetch_assets.py` and `fetch_sectors.py` (build `data/assets.csv` and `data/sectors.csv` from yfinance and mfapi.in; git-ignored, regenerate them), `test_rotation.py`, `test_sector.py`. Results are in `results/{rotation,sector,dip_mix}/`.

### Refined picks and exits, fundamentals, regime switching, fresh 2010–15 holdout (2026-11-17)

`refine.py` adds a trend/near-high/volatility filter, a rank buffer, an SMA100 stop, volatility targeting, a Screener growth filter (`fundamentals.py`) and a four-state regime ladder (Nifty trend, Midcap 50 breadth, Nifty volatility). The 2024–26 window was examined month by month while diagnosing the regime book, so it is burned. The same frozen code was then run once on a fresh window, 2010-04 → 2015-12 (`ERA=early`; Nifty 7.5%, so 2× = 14.9%). **0 of 13 books pass.**

| Book | 2016–23 Calmar | 2024–26 Calmar | 2010–15 CAGR / DD / Calmar |
|---|---|---|---|
| Asset trend (`asset_only`) | 0.98 | 1.89 | 11.7% / −5.0% / 2.34 |
| Regime ladder (`g_regime`) | 1.34 | 0.24 | 16.8% / −12.7% / 1.32 |
| Regime ladder, two-signal switch (`g_regime_hold`) | 0.89 | 0.30 | 19.2% / −13.4% / 1.44 |
| 50% refined momentum + 50% asset trend (`r_all_half`) | 1.05 | 1.06 | 13.4% / −13.5% / 0.99 |

- Asset trend clears the Calmar target in two windows but earns 2× Nifty only when the Nifty is weak. The stock books earn 2× Nifty but draw down too far. No book does both in any one window.
- The 2010–15 universe is today's NSE list (882 names with prices by 2010-04, delistings missing), which flatters the stock books, and they still fail.
- Fundamentals books are 2016–26 only: Screener annual figures start FY2015.

RISK: delisted stocks are missing; sector indices are price indices (no dividends); yfinance has split artefacts (removed in assets by `despike()`, but not in stock prices: 39 suspect cells); thin ETFs (LTGILTBEES, HNGSNGBEES) quote noisily; NSE factor indices were unavailable, so low-vol 30 is rebuilt from prices; mfapi.in and ticker maps are UNVERIFIED; the holdout is 2.9 years.

## Nifty 50, 2021-01-01 → 2024-12-31 (follow-up check)

`python run.py nifty50` → `results/nifty50/`. Same rules and costs. Only the 50 current Nifty 50 stocks can trade. RS rank and sector rank still use the whole Nifty 500 cross-section. Price data is cut at 2024-12-31, so no exit can use a later bar. Benchmark: NIFTYBEES, total return.

| | Primary | Relaxed | NIFTYBEES B&H |
|---|---|---|---|
| Closed trades | 0 | 3 (BEL, SBIN, NTPC; all stopped out) | – |
| Total return / CAGR | 0.00% / 0.00% | −1.26% / −0.32% | 76.82% / 15.33% |
| Max DD | 0.00% | −1.26% | −16.11% |
| Exposure | 0% | 0.19% | 100% |

**Why so little happens: the bottleneck is the stack of gates plus a rare trigger, not one bug.** (An earlier version of this paragraph compared 1,919 setups from 2014–2024, including warm-up years, with 18 entries from 2021–2024. That mixed two periods, and 1,919 counted (swing low, swing high) pairs, not distinct rallies. The figures below are in-window only.)

Funnel for swing highs inside 2021–2024 (each row keeps setups that passed every row above it):

| Stage | Kept | Pass rate |
|---|---|---|
| ≥ 20% advance in 21–63 bars (835 SL→SH pairs from 626 distinct swing lows) | 835 | – |
| POC in the upper 40% of the advance | 269 | 32% |
| Close crosses back above POC (the trigger) | 96 | 36% |
| Pullback 38.2–61.8% | 48 | 50% |
| ≤ 2 closes below VAL | 46 | 96% |
| Pullback volume ≤ 0.8× advance | 21 | 46% |
| Next open fillable (≤ 3% above POC, above stop) | 18 | 86% |

Removing one gate at a time (all others kept) gives entries in 2021–2024 of:

| Gate removed | Entries |
|---|---|
| none (baseline) | 18 |
| volume contraction | 38 |
| retracement band | 36 |
| advance ≥ 20% → ≥ 10% | 28 |
| POC upper 40% | 22 |
| gap guard / pullback 5–20 → 3–40 bars | 21 / 21 |
| cooldown | 19 |
| VAL defended | 18 |
| advance 21–63 → 10–126 bars | 10 (fewer: a wider window picks an older, lower swing low and moves the POC) |
| reclaim at VAH instead of POC | 10 |
| **all five profile/pullback filters off** | **124** |

No single gate is the bottleneck: removing any one at most doubles the count. Even with all five filters off, the trigger alone allows 124 entries, about 0.6 per stock per year. That trigger is "close crosses back above the advance POC, 5–20 sessions after a fresh high, at the end of a 21–63-bar advance of 20%+". The six AND-ed gates multiply to about 2% (835 → 18). Reproduce with `python funnel_audit.py`.

### DEMA-10 trail exit (`python run.py nifty50_dema`)

Requested change: no fixed target. Exit the whole position at the next open after the first close below the 10-day DEMA (2·EMA − EMA(EMA), α = 2/11). The initial stop is kept, and a gap through it fills at the open. TP1/TP2, the runner, the VAL invalidation and the time stop are all off. The R:R gate is dropped because it is TP1-based. Entries are unchanged.

| | Primary | Relaxed | Event level (all 18 setups) |
|---|---|---|---|
| Closed trades | 2 (both losers) | 3 (1 winner) | 18 |
| Win rate | 0% | 33.3% | 33.3% |
| Avg win / avg loss | – / −3.21% | +1.07% / −3.21% | – |
| Profit factor | 0.00 | 0.18 | 0.41 |
| Mean / median net per trade | – | – | −0.71% / −0.54% |
| Mean excess vs NIFTYBEES | – | – | −0.68% |
| Median hold | – | – | 5 sessions |
| CAGR / max DD | −0.11% / −0.44% | −0.09% / −0.44% | – |

A 10-day DEMA on daily bars hugs price, so most trades exit on the first down close, a median of 5 sessions in. That is worse than the HVRP targets on these 18 setups (event PF 0.41 vs 1.07). Hand check: BEL closed at 66.77 on 2021-10-28, below DEMA 67.91, and exited at the 10-29 open of 65.93, above the 63.92 stop. That matches `trades.csv`.

**Hand audit against raw yfinance bars (no code bug found):**

| Trade | Check | Result |
|---|---|---|
| BEL signal 2021-10-26 | SL 54.12 → SH 73.83 (+36%). POC 68.51 sits at 73% of the range. The close crossed POC (67.10 → 68.73). Pullback low 64.58 gives retracement (73.83−64.58)/19.71 = 0.47. Stop = 64.58 − 0.25×ATR = 63.92. TP1 = SH = 73.83 | matches the rules |
| BEL exit 2021-10-29 | Low 61.15 ≤ stop 63.92, open 65.93 above the stop → filled at the stop (63.84 after slippage). High 72.95 < TP1 | correct |
| SBIN exit 2023-01-27 | 01-25 low 567.40 stayed just above the stop (567.34). On 01-27 the open 568.00 was above the stop and the low 532.25 below it → stop fill | correct |
| NTPC 2024-05-27 / 06-04 | High 380.50 ≥ TP1 380.40 → 40% sold at TP1. 06-04 (election-result day) low 313.95 < stop → remainder stopped | correct |

**The likeliest "mistake" is in the rules as interpreted, not in the code:**
1. **TP1 = nearest HVN above entry.** The entry sits next to the POC, and the next volume node above is often only a few ticks away. In 9 of the 18 setups the planned TP1 is less than 0.6R (12 are below 1R) (ASIANPAINT 0.01R, SBILIFE 0.17R). So 40% of the position is sold for almost nothing, while losers take the full stop. This is also why the R:R ≥ 1.5 gate removes most signals.
2. **Sizing.** At 0.5% risk per trade, with at most 8 positions and about 4–5 signals a year, the book is 99%+ cash. Portfolio CAGR cannot get near the index whatever the per-trade edge. That is the PDF's sizing taken literally.
3. **Volume contraction ≤ 0.8×** removes 64% of the setups still alive at that stage (108 → 39).

None of these were changed here. Changing them after seeing results would be tuning on the same data.

## Data used

| Item | Source | Notes |
|---|---|---|
| Daily OHLCV, 2014-01-01 → 2026-11-13 | yfinance 1.8.0 (`auto_adjust=False`) | `Open/High/Low/Close/Volume` are split-adjusted and not dividend-adjusted. Checked on NVDA 10:1 (2024-06-10) and RELIANCE 1:1 bonus (2024-10-28). Signals and fills use these prices. |
| Nifty 50 list | `data/nifty50.csv`: NSE list downloaded 2026-11-15 (archives.nseindia.com) | Current constituents only. |
| India universe | `data/nifty500.csv`: NSE Nifty 500 list downloaded 2026-11-15 (archives.nseindia.com) | **Current** constituents only, with NSE "Industry" as sector (21 groups). 495/496 symbols returned data. |
| US universe | `data/sp500_history.csv`: point-in-time S&P 500 membership from github.com/fja05680/sp500 (trimmed to 2013+) | 784 tickers were members at some point. **Only 477 have yfinance data; 67.87% of member-days have a price.** |
| US sectors | `data/us_sectors.csv` from yfinance `.info` (current sector) | 168/784 `Unknown` (mostly delisted). Those stocks can never pass the sector gate. |
| Benchmarks | NIFTYBEES.NS and SPY `Adj Close` (total return) | RS and regime use ^NSEI and SPY. |
| Bad prints | Closes < 0.6× or > 1.67× their centred 5-bar median are dropped | 6 removed in India (including NIFTYBEES 2019-12-19/20 at 1/10 price) and 3 in the US. |

Backtest window: signals and entries from **2016-01-01** (2014–15 is indicator warm-up) to **2026-11-13**, about 10.9 years. Starting capital is 10,000,000 in local currency.

## Rules as interpreted

Daily bars only. A signal is computed at the close of day t from data ≤ t and filled at the open of t+1.

| Block | Coded rule | Source |
|---|---|---|
| Universe | close ≥ ₹50 / $10; median 20-day traded value ≥ ₹10 cr / $20M; ≥ 252 bars of history; volume > 0; US must be an S&P 500 member that day | DEFAULT |
| Swing low (SL) | Fractal low with 3 bars on each side, usable only 3 bars later | PDF p.2 (causal pivots); k=3 DEFAULT |
| Advance | SL → SH, where SH is the highest high since SL, gain ≥ 20%, 21–63 bars | PDF p.2 |
| Advance-only profile | Bars SL..SH frozen; 50 bins; each bar's volume spread uniformly over its range; POC = max bin; value area 70% grown from POC; HVN = local max ≥ 1.5× mean bin | PDF p.2; binning DEFAULT |
| Accumulation | POC at or above 60% of the SL→SH range ("upper 40%") | PDF p.2 (p.1 says "upper third"; tested as a variant) |
| Pullback | 5–20 sessions after SH; depth (SH − pullback low)/(SH − SL) in [0.382, 0.618]; ≤ 2 closes below VAL, with the reclaim within 5 sessions of the first; pullback mean traded value ≤ 0.8× advance mean | PDF p.2; numbers DEFAULT |
| Acceptance / entry | Close crosses back above the frozen advance POC (`close[t] ≥ POC > close[t−1]`); fill at next open; skip if the open is > 3% above POC or ≤ stop | PDF p.2 ("reclaim of the predefined VAH or POC") |
| Strong stock | Composite of 63- and 126-day excess return over the index, percentile-ranked; top 30% | PDF p.4 lookbacks; cut DEFAULT |
| Sector rotation | Monthly. Sector = equal-weight index of eligible members. Score = (z momentum[63/126/252d excess] + participation[z breadth >SMA50 + z(EW−CW 63d)] − crowding[z extension vs SMA200 + z top-3 traded-value share]) / 3. Trade only the top 3 sectors (relaxed: top 5), using the rank from the last month-end before t | PDF p.5 formula; Quality, Valuation, Flows and Regime-fit dropped (NEEDS-DATA), weights renormalised |
| Market regime | Index close > its 200-day SMA | PDF p.6 (test with and without) |
| Stop | Pullback low − 0.25×ATR14. Gaps fill at the open. Stop wins a bar where stop and target both trade | PDF p.3 |
| Targets | TP1 = nearest of {SH, HVN above entry}, 40%. TP2 = entry + (SH − SL) measured move, 40%. Runner 20% trails confirmed swing lows after TP2 | PDF p.3 example split |
| Other exits | 2 closes below advance VAL → exit next open. 20 sessions with TP1 not hit and close < halfway to TP1 → exit next open | PDF p.1/p.3; numbers DEFAULT |
| R:R gate | (TP1 − entry)/(entry − stop) ≥ 1.5. **Primary only** | DEFAULT, not in PDF |
| Sizing | qty = 0.5% equity / (entry − stop + 0.1%); caps of 20% equity per name, 35% per sector, 2% of ADV, cash only; max 8 positions; ties ranked by RS | PDF p.3 formula; numbers DEFAULT |
| One setup per (SL, SH) | Consumed on first trigger, then a 20-session cooldown per stock | DEFAULT |

**Deviations from the spec:**
1. `RS_pb ≥ 0` (the stock beats the index during its own pullback) is not used as a hard gate. A stock that pulled back 38–62% almost never beats the index over that window, so the gate would keep only bear-market signals. It is logged in `signals_*.csv`.
2. The AQS composite score is not implemented. RS rank breaks ties when slots are scarce, and slots were never scarce.
3. "Relaxed" config. See the Verdict section for when and why it was chosen.

## Costs and slippage

| | India (NSE delivery) | US |
|---|---|---|
| Statutory/fees | Buy: STT 0.1% + stamp 0.015% + exchange 0.00297% + SEBI 0.0001% + 18% GST on exch+SEBI. Sell: STT 0.1% + exch + SEBI + GST + ₹16 DP charge. Brokerage ₹0 | SEC fee 0.00278% on sells |
| Slippage | 10 bps per side | 5 bps per side |
| Impact | 0.5 × σ20 × √(order value / ADV20), per side | same |
| Stress | `costs_x2` / `relaxed_costs_x2` rows double all three | same |

All fee rates are **UNVERIFIED** (2024–25 schedules from memory, not checked against a broker).

## Results

Equity curves (relaxed config; the primary India curve is flat at 1.0):

![India](results/india/relaxed/equity_curve.png)
![US](results/us/relaxed/equity_curve.png)

### Metrics, 2016-01-01 → 2026-11-13 (net of costs; Sharpe and Sortino use rf = 0)

| Metric | India primary | India relaxed | NIFTYBEES B&H | US primary | US relaxed | SPY B&H |
|---|---|---|---|---|---|---|
| Trades (closed) | 0 | 48 | – | 0 (1 open at end) | 11 (2 open at end) | – |
| Win rate | – | 22.9% | – | – | 9.1% | – |
| Total return | 0.00% | −0.62% | 256.05% | 2.25% | −0.10% | 346.24% |
| CAGR | 0.00% | −0.06% | 12.40% | 0.21% | −0.01% | 14.77% |
| Max drawdown | 0.00% | −5.65% | −36.34% | −0.83% | −3.27% | −33.72% |
| Max DD duration (sessions) | – | 1,865, not recovered (peak 2019-05-02) | 203 (2020-01-17 → 2020-11-09) | 14 | 2,240 (2017-11-29 → 2026-10-28) | 121 (2020-02-19 → 2020-08-10) |
| Sharpe | – | −0.03 | 0.89 | 0.42 | −0.01 | 0.87 |
| Sortino | – | −0.04 | 1.25 | 0.70 | −0.01 | 1.22 |
| Calmar | – | −0.01 | 0.34 | 0.25 | −0.00 | 0.44 |
| Profit factor | – | 0.96 | – | – | 0.31 | – |
| Avg win / avg loss (% of cost) | – | +19.23% / −4.66% | – | – | +12.99% / −4.62% | – |
| Avg R per trade | – | −0.02 | – | – | −0.56 | – |
| Exposure (avg invested / equity) | 0% | 2.48% | 100% | 0.21% | 1.00% | 100% |
| Days with any position | 0% | 37.8% | – | 1.6% | 10.0% | – |
| Turnover (× equity / yr) | 0 | 0.38 | – | 0.01 | 0.12 | – |
| Beta vs benchmark | – | 0.02 | 1 | 0.00 | 0.01 | 1 |
| Alpha (annualised) | – | −0.30% | – | 0.18% | −0.10% | – |

**First 80% vs last 20% of the period.** Nothing was tuned, so this split only checks stability.

| | India relaxed | NIFTYBEES | US relaxed | SPY |
|---|---|---|---|---|
| 2016-01 → 2024-09 CAGR | 0.19% | 15.54% | −0.23% | 14.18% |
| 2024-09 → 2026-11 CAGR | −1.08% | 0.56% | 0.86% | 16.62% |

### Per-year (relaxed)

| Year | India strat | NIFTYBEES | trades | win% | US strat | SPY | trades | win% |
|---|---|---|---|---|---|---|---|---|
| 2016 | −0.39 | 3.71 | 2 | 0 | 0.00 | 13.59 | 0 | – |
| 2017 | 1.64 | 29.89 | 1 | 0 | −0.52 | 21.71 | 1 | 0 |
| 2018 | 1.09 | 4.82 | 1 | 100 | −0.52 | −4.57 | 1 | 0 |
| 2019 | −1.48 | 13.61 | 5 | 20 | −0.26 | 31.22 | 1 | 0 |
| 2020 | −0.29 | 15.42 | 1 | 0 | 0.00 | 18.33 | 0 | – |
| 2021 | −1.60 | 25.97 | 3 | 0 | −0.84 | 28.73 | 2 | 0 |
| 2022 | −0.93 | 5.46 | 4 | 0 | 0.00 | −18.18 | 0 | – |
| 2023 | 4.15 | 21.01 | 7 | 71.4 | 0.19 | 26.18 | 4 | 25 |
| 2024 | 0.18 | 10.36 | 8 | 25 | 0.00 | 24.89 | 0 | – |
| 2025 | −1.63 | 11.66 | 12 | 16.7 | −0.07 | 17.72 | 0 | – |
| 2026 YTD | −1.20 | −2.94 | 4 | 0 | 1.95 | 11.49 | 2 | 0 |

Full tables: `results/<market>/<config>/per_year.csv`.

### Setup funnel (primary, distinct SL→SH setups, whole 2014–2026 history)

| Stage | India | US |
|---|---|---|
| Advance ≥ 20% in 21–63 bars | 15,097 | 13,544 |
| POC in upper 40% | 4,944 | 4,886 |
| Close reclaims POC | 1,882 | 1,868 |
| Pullback 38.2–61.8% | 1,018 | 849 |
| VAL defended | 992 | 821 |
| Volume contraction ≤ 0.8 | 495 | 157 |
| Fillable next open (gap guard, stop) | 413 | 131 |
| **R:R ≥ 1.5** | **54** | **16** |
| Entry ≥ 2016-01-01 | 53 | 15 |
| RS top 30% | 16 | 4 |
| Sector top 3 | 1 | 1 |
| Regime on | **0** | **1** |

### Event study: each setup as one equal-weight trade, net of round-trip costs

| Stage (India) | events | win% | mean net | median net | PF | mean R | mean excess vs NIFTYBEES |
|---|---|---|---|---|---|---|---|
| All fillable setups | 392 | 26.3 | +0.71% | −3.27% | 1.21 | +0.04 | −0.90% |
| + R:R ≥ 1.5 | 53 | 34.0 | +0.35% | −3.06% | 1.14 | −0.03 | −0.21% |
| + R:R, + RS top 30% | 16 | 25.0 | +0.49% | −2.74% | 1.18 | −0.22 | +0.67% |
| no R:R, RS, sector top 5 | 87 | 27.6 | +1.67% | −3.28% | 1.46 | +0.13 | −0.40% |
| relaxed (+ regime) | 48 | 22.9 | +0.91% | −3.58% | 1.26 | −0.01 | +0.65% |

| Stage (US) | events | win% | mean net | median net | PF | mean R | mean excess vs SPY |
|---|---|---|---|---|---|---|---|
| All fillable setups | 121 | 26.4 | +1.89% | −2.42% | 1.67 | +0.34 | −2.27% |
| + R:R ≥ 1.5 | 14 | 35.7 | +0.95% | −2.26% | 1.44 | +0.18 | −2.27% |
| + R:R, + RS top 30% | 3 | 66.7 | +13.32% | +17.88% | 57.2 | +3.41 | +3.53% (n=3, noise) |
| no R:R, RS, sector top 5 | 14 | 7.1 | −2.82% | −3.96% | 0.25 | −0.52 | −3.43% |
| relaxed (+ regime) | 11 | 9.1 | −2.88% | −4.47% | 0.29 | −0.52 | −4.20% |

The first-80%/last-20% splits are in `results/<market>/event_study.csv`. Positive mean net with negative excess means the setups mostly ride market beta. The win rate is low (~25%) because the exits cut losers at the stop and let a few winners run. No cell has enough events, or a stable enough sign across the split, to claim an effect. No significance test was run (see NOT RUN).

### Trial ledger: every variant run, none selected after the fact

`results/<market>/variants.csv`. India:

| Variant | CAGR | Max DD | Sharpe | Trades | Win% | PF | Exposure |
|---|---|---|---|---|---|---|---|
| primary | 0.00 | 0.00 | – | 0 | – | – | 0.00 |
| relaxed | −0.06 | −5.65 | −0.03 | 48 | 22.9 | 0.96 | 2.48 |
| no_sector_gate | −0.26 | −3.71 | −0.38 | 10 | 20.0 | 0.20 | 0.38 |
| no_regime_gate | 0.17 | −0.27 | 0.76 | 1 | 100 | – | 0.07 |
| no_rs_gate | −0.25 | −2.64 | −0.56 | 5 | 0.0 | 0.00 | 0.21 |
| costs_x2 | 0.00 | 0.00 | – | 0 | – | – | 0.00 |
| relaxed_costs_x2 | −0.26 | −6.17 | −0.17 | 48 | 22.9 | 0.83 | 2.48 |
| no_rr_gate | 0.09 | −4.79 | 0.09 | 31 | 25.8 | 1.12 | 1.67 |
| reclaim_vah | 0.00 | 0.00 | – | 0 | – | – | 0.00 |
| poc_upper_third | 0.00 | 0.00 | – | 0 | – | – | 0.00 |

The US ledger is in `results/us/variants.csv`. Its best row is `no_sector_gate` at 0.68% CAGR from 3 closed trades.

### Trade log

`results/<market>/{primary,relaxed}/trades.csv`. Columns: ticker, sector, signal/entry/exit dates, fill price, qty, stop, TP1, TP2, planned R:R, net P&L, return %, R multiple, sessions held, exit reason, and every partial exit leg (`date:reason:qty@price`). All raw signals with their gate flags are in `results/<market>/signals_*.csv`.

## Bias controls

- **Look-ahead.**
  - Pivots are used only k=3 bars after the pivot bar. The test truncates at every t and checks that no pivot changes.
  - The profile is frozen at SH.
  - The scan rerun on data cut at t+1 gives an identical signal (test).
  - Fills are at the next open. Close-based exits fill at the next open.
  - Sector ranks use the last month-end before t. RS ranks and the regime use closes ≤ t.
- **Survivorship.** US uses point-in-time S&P 500 membership, but see RISK. India does not; see RISK.
- **Same-bar ambiguity.** The stop wins. Gaps fill at the open, never at the stop price.
- **Tests have bite.** 26 tests in `test_hvrp.py` and `test_run.py`. Mutants of `hvrp.py`, each killed. A first run (6/6): pivot peeks one extra bar, reclaim cross not required, intrabar stop disabled, invalidation disabled, pending exit filled at close, value area 30%. A second run on the final tests (12/12) disabled, one at a time, each scan gate (POC position, advance size, retracement, VAL defence, contraction, fillable open, R:R), the eligibility check, the time stop, the trail, the TP gap fill and the end-of-data leg. `test_run.py` pins the portfolio cash accounting, an end-of-data position not counted as a closed trade, and the max-DD duration measured from the last session at the peak; both tests failed before those fixes and pass after. `run.py` beyond those two paths (data loading, sector ranks, caps) has no unit test.

## RISK

- **India survivorship bias.** The universe is today's Nifty 500, and no free point-in-time NSE constituent history was found. Stocks that were dropped or delisted after 2016 are missing, which inflates long-side results. The strategy still showed no edge.
- **US survivorship and coverage.** Only 67.87% of S&P member-days have yfinance prices. Missing names are mostly delisted or acquired, so the remaining bias is upward. Some historical tickers may now point to a different company in yfinance (symbol reuse); not checked.
- **Sectors are current, not point-in-time.** NSE Industry and yfinance GICS today, applied backwards. 168 US names are `Unknown` and can never pass the sector gate.
- **Daily-bar volume profile** spreads each bar's volume uniformly over its range. It is a proxy for the PDF's trade-level profile. Order-flow/delta (the AQS "D") is absent.
- **Strategy P&L excludes dividends** (unadjusted prices). The benchmark includes them (`Adj Close`). This is conservative for the strategy by roughly 1–1.5%/yr × 2.5% exposure, which is negligible.
- **Bad-print filter** uses a centred median, so it looks 2 bars ahead to decide only whether a print is bad. 9 bars were affected in total.
- **Relaxed config chosen after seeing the primary result.** It was chosen on counts, not returns, but it is not a clean pre-registration. Treat its numbers as exploratory.
- **Open positions at the end** are marked at the last close in equity and left out of trade and event stats. US primary's only trade and 2 US relaxed trades are in that state.
- **Nifty 50 run uses today's Nifty 50.** Stocks that were added during 2021–2024 are in the sample for the whole period, and dropped ones are missing (survivorship). No point-in-time Nifty 50 list was used.
- **Small samples.** The best-looking cells have n ≤ 16. Treat them as noise.
- **Capacity/impact model** is a generic square-root model with k=0.5, not calibrated to NSE/US order books.

## NOT RUN

- Matched controls from the PDF (random-entry, momentum-only, pullback-only, breakout-only, sector-only).
- Block-bootstrap confidence intervals, Holm correction, deflated Sharpe.
- AQS score and grade bands. Quality, Valuation, Flows and Regime-fit sector blocks. India VIX and breadth regime components.
- Breakout-after-higher-low entry (alternative 7b). Acceptance-overlay variant (2 closes above level). Reclaim-volume ≥ 1.3× overlay.
- Intraday execution, delivery %, ASM/GSM surveillance exclusions, market-cap filter.
- Walk-forward re-fitting. Nothing is fitted, so this does not apply.

## UNVERIFIED

- Every cost rate in the Costs table.
- yfinance data quality beyond the two split spot-checks and the bad-print filter.
- Accuracy of the fja05680/sp500 membership file.
- yfinance `.info` sector labels.
- NSE Nifty 500 list contents as of 2026-11-15.
- yfinance redistribution terms. Cached price data is git-ignored and not committed for that reason.

## Reproduce

```bash
cd research/strong-stock-backtest
uv run --with-requirements requirements.txt pytest -q -p no:cacheprovider
uv run --with-requirements requirements.txt python run.py india us
uv run --with-requirements requirements.txt python run.py nifty50 nifty50_dema
uv run --with-requirements requirements.txt python funnel_audit.py
PYTHONPATH=. uv run --with-requirements requirements.txt python fetch_assets.py
PYTHONPATH=. uv run --with-requirements requirements.txt python fetch_sectors.py
PYTHONPATH=. uv run --with-requirements requirements.txt python rotation.py
PYTHONPATH=. uv run --with-requirements requirements.txt python sector.py full
PYTHONPATH=. uv run --with-requirements requirements.txt python refine.py
ERA=early PYTHONPATH=. uv run --with-requirements requirements.txt python fetch_assets.py
ERA=early PYTHONPATH=. uv run --with-requirements requirements.txt python fetch_sectors.py
ERA=early PYTHONPATH=. uv run --with-requirements requirements.txt python refine.py
```

The first run downloads about 190 MB into `data/cache/` (git-ignored). Later runs read the cache. Prices are re-downloaded on a fresh clone, so numbers can drift as Yahoo revises history. Versions used: Python 3.12.13, yfinance 1.8.0, pandas 3.1.1, numpy 2.5.4, matplotlib 3.11.2.

Files: `hvrp.py` holds the pure signal and exit logic. `run.py` holds data, cross-section, portfolio, metrics and plots. `test_hvrp.py` (signal/exit logic) and `test_run.py` (portfolio accounting, drawdown) hold the self-checks.
