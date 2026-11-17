# Attempt log (copied from the shared session notes, 2026-11-17)

Every variant run in this folder's research, including the failures, so the number of tries is visible.

# Strong-stock backtest — attempts vs gate (win >80%, CAGR >20%)

## 2026-11-16 dip_mix grid (dev 2016-2023), 12 variants, 0 pass, holdout not opened
Uncommitted in worktree magical-wiles-d22406: dip.py edits (rule, size_bucket, quota, exposure), test_dip.py prev_high test, dip_mix.py.
Best: prev_high|A_flag|10x10 win 68.0 CAGR 13.0 MDD -23.6 Sharpe 1.30; prev_high|A_or_B|5x20 win 66.9 CAGR 16.3 MDD -31.4.
Event-level win by size bucket: L 67-71, M 69-70, S 72-75 (S only ~100 trades).

## 2026-11-16 rotation.py (monthly momentum top 20, dev 2016-2023), 14 variants
CAGR >20 met by 9 variants (best MS|reg 30.9% CAGR, MDD -29.7, Calmar 1.04, Sharpe 1.65); position win 54-57% so 0 pass the 80% gate. Holdout not opened. Universe = today's Nifty 500 (survivorship). Independent gross check ALL|raw 39.4% vs engine net 36.7%. Uncommitted: rotation.py, test_rotation.py.

## 2026-11-16 rotation at Rs 2 cr liquidity + L/M/S blends, 14 variants, dev only
M|reg 32.8% CAGR MDD -30.7 Calmar 1.07; blend_20_40_40|reg 27.9% MDD -28.2 Calmar 0.99. Position win 55-60%: 0 pass the 80% gate. S bucket empty before 2021 (today's Nifty 500 list), so S and blends are distorted. Renamed bottleneck.py -> funnel_audit.py (it shadowed pandas' optional 'bottleneck' import).

## 2026-11-16 rotation on nse_all (2403 NSE EQ stocks, Rs 2 cr) + risk-off diversifiers, 29 variants, dev only
Survivorship: today's Nifty 500 list LMS-cash 31.1% CAGR vs whole-market ranks 21.8%. Best realistic: M|raw 34.6% CAGR -36.2% MDD Calmar 0.95; blend_20_40_40|cash 22.8% -33.6%. 'def' mode worsens MDD 9-11 pts: momentum picks Nasdaq/S&P as defence (Nov 2018). Nifty-50 regime misses the 2018-19 midcap bear. Position win 50-57%: 0 pass gate.

## 2026-11-16 sector.py (sector rotation, dev 2016-2023), 9 variants, pre-registered in docstring
Books: sect3, sect3_trend, sect3_etf_trend, sect_ew (control), stk_top3sect|raw/safe, stk_labelled|raw/safe (control).
Data check: 14 NSE sector price indices via yfinance, full 2014-2026, no stale runs. ETF tracking corr 0.91-0.99 except
INFRABEES 0.66 / CONSUMBEES 0.44 (Rs 1-2 lakh/day traded). yfinance BANKBEES/PSUBNKBEES bad prints Dec 2019 (-90%/+899%):
ETF prices not traded, indices traded instead. Only BANKBEES (6.9 cr) and CPSEETF (3.2 cr) clear Rs 2 cr median TV in 2016-23.
Result (dev): CAGR / maxDD / position win: sect3 14.7/-45.9/56.5; sect3_trend 13.9/-24.5/58.5; sect3_etf_trend 6.3/-35.9/64.0;
sect_ew 14.9/-41.0; stk_top3sect raw 26.3/-41.7/57.1, safe 24.7/-25.8/56.8; stk_labelled raw 41.6/-40.8/55.8, safe 37.6/-31.2/55.9
(labelled = today's Nifty 500, survivorship). NIFTYBEES 14.6/-36.3. Sector filter COSTS 15 CAGR pts vs same universe. 0/9 pass gate.
Running total of variants tried: ~129.

## 2026-11-16 sector.py v2 (user: drop sector filter; sector-trend as defensive sleeve), 4 new variants pre-registered
lms|raw, lms|safe (gilt/gold control), lms|sectsafe (sect3_trend when Nifty<200SMA), lms70_sect30. Whole-market LMS, no labels.
Result (dev) CAGR/maxDD/Calmar/pos win: lms|raw 26.1/-44.6/0.59/52.8; lms|safe 25.8/-39.4/0.65/52.5; lms|sectsafe 26.3/-36.1/0.73/52.6;
lms70_sect30 23.2/-36.6/0.63/53.6. Risk-off months 23 of 96. 0/4 pass gate. Running total ~133 variants.

## 2026-11-16 sector.py v3: midcap/breadth risk-off triggers -> sect3_trend, 3 variants pre-registered
lms|mid (Nifty Midcap 50 < SMA200), lms|breadth (<50% of LMS above own SMA200), lms|nifty_mid (Nifty50 rule OR mid rule).
Result (dev) CAGR/maxDD/Calmar: lms|mid 26.2/-36.3/0.72; lms|breadth 21.3/-49.1/0.43; lms|nifty_mid 25.7/-36.3/0.71. 0/3 pass.
Max DD for every gated stock book = 2018-01-09 -> 2019-08-01 (midcap bear). Mid trigger fired 14 months in 2018-19 but whipsawed
(off Mar18, on Apr, off May-Jul, on Aug, off Sep18-Feb19, on Mar-Jun19, off Jul-Oct19): each re-entry bought into the next leg down.
Ungated books' max DD = Aug 2018 -> Mar 2020. Running total ~136 variants.

## 2026-11-17 sector.py full (user: "test and verify from 2016-2026 full"), 4 new books pre-registered + all old books rerun
New: lowvol30, factor_blend, asset_trend, combo. Holdout opened for ALL books; verdict counts only for combo and lms|sectsafe
(named before the run). Data fix first: assets.csv had yfinance split artefacts (GOLDBEES/NIFTYBEES/HNGSNGBEES -90% 2019-12-19..20,
MON100 June 2021) -> despike() in fetch_assets.py; earlier def/safe runs marked those days at the bad price (rebalance days unaffected).
NSE factor indices (Mom30, LowVol30, Alpha, Quality) not on yfinance; niftyindices.com API call was refused by the permission
classifier, so lowvol30 is rebuilt from prices.
Result full 2016-01..2026-11 (CAGR/maxDD/Calmar; dev CAGR/DD; HOLDOUT 2024-26 CAGR/DD):
 lms|sectsafe 17.5/-36.1/0.49; dev 26.3/-36.1; HOLD -4.0/-34.2  <- candidate FAILS out of sample
 combo        14.4/-19.5/0.74; dev 17.6/-19.5; HOLD  5.9/-12.2  <- candidate: below 20% CAGR, ~index return, lower DD
 info: asset_trend 11.9/-10.8/1.10 (hold 15.7/-8.3), lowvol30 12.1/-30.1, factor_blend 16.7/-37.3, lms|raw 20.2/-44.6 (hold 4.7/-41.7)
 NIFTYBEES 12.4/-36.3 (hold 6.3/-15.2). 0 books pass gate. Momentum dev edge did not survive 2024-26. Running total ~140 variants.
