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

## 2026-11-17 refine.py (user: keep researching, refine picks and exits; target Calmar >= 1.75 and CAGR >= 2x Nifty), 7 books pre-registered
r_base, r_stop (close < SMA100 -> exit next open), r_filter (close > SMA200, >= 75% of 252d high, not top-fifth vol),
r_buffer (hold while rank <= 40), r_all (F+B+S), r_all_trend (asset_trend when Nifty < SMA200), r_all_half (50/50 with asset_trend).
Gate: pass in BOTH dev 2016-23 and 2024-26 separately. 2024-26 was seen last round, so it is no longer a clean holdout.
Result (full CAGR/DD/Calmar | dev CAGR/DD/Calmar | 2024-26 CAGR/DD/Calmar; Nifty dev 14.63, 2024-26 6.34). 0/7 pass.
 r_base 20.2/-44.6/0.45 | 26.1/-44.6/0.59 | 4.7/-41.7/0.11
 r_stop 14.1/-45.5/0.31 | 19.6/-45.5/0.43 | -0.2/-44.6/-0.01   (SMA100 stop alone hurts: whipsaw, idle cash)
 r_filter 22.6/-38.2/0.59 | 27.5/-38.2/0.72 | 9.8/-30.4/0.32
 r_buffer 20.2/-43.3/0.47 | 28.0/-36.4/0.77 | 0.7/-43.3/0.02
 r_all 20.5/-28.6/0.72 | 24.1/-28.6/0.84 | 11.0/-24.5/0.45
 r_all_trend 19.1/-35.7/0.53 | 22.6/-35.7/0.63 | 9.6/-11.7/0.82
 r_all_half 16.6/-16.9/0.98 | 17.7/-16.9/1.05 | 13.7/-12.9/1.06   (best: stable Calmar ~1.05 both windows; 2.15x Nifty in 2024-26, 1.2x in dev)
Running total ~147 variants.

## 2026-11-17 refine.py vol-target batch, 3 books pre-registered
v_all15 (r_all scaled to 15% ex-ante vol, 60-session, rest liquid), v_all12 (12%), v_half15 (50% v_all15 + 50% asset_trend). Same both-windows gate.
Result (full | dev | 2024-26): 0/3 pass.
 v_all15 17.0/-27.9/0.61 | 19.8/-27.9/0.71 | 9.5/-17.1/0.56
 v_all12 14.9/-25.6/0.58 | 17.1/-25.6/0.67 | 8.8/-13.4/0.66
 v_half15 14.7/-16.4/0.90 | 15.5/-16.4/0.94 | 12.7/-8.5/1.50
Monthly vol targeting cuts return more than drawdown (dev DD barely moves: the 2018-20 falls are faster than a monthly rescale).
Running total ~150 variants.

## 2026-11-17 refine.py fundamentals batch, 3 books pre-registered (fundamentals.py docstring)
f_base, f_all, f_half. Growth test: 3y sales and net-profit CAGR > 15%, profitable then and now, public FY end + 60 days,
lapses after 315 sessions. Source: GARP session's Screener.in cache (read-only, 1,639 names liquid since 2020: hindsight universe).
INVALID RUN (not a result): the GARP Screener fetch died on a ConnectTimeout after 379 pages, so f_* used 395 of 2,403
names, almost all tickers starting with digits or A-D. f_base 17.0/-42.8, f_all 16.9/-29.2, f_half 14.8/-17.2 are not
evidence either way. Rerun when the cache is complete. results/refine/metrics_full_nse_all.json holds this partial run.
Rerun on the complete cache (1,639 pages, 0 missing; 1,639 of 2,403 stocks covered). 0/3 pass.
 f_base 15.4/-54.9/0.28 | 14.5/-54.9/0.26 | 17.8/-32.1/0.55   (growth-only momentum: worse dev DD than plain momentum)
 f_all  18.0/-24.7/0.73 | 19.5/-24.7/0.79 | 15.7/-23.4/0.67   (vs r_all 20.5/-28.6; holdout CAGR 11.0 -> 15.7)
 f_half 15.3/-16.0/0.96 | 15.3/-16.0/0.96 | 16.0/-13.9/1.16   (vs r_all_half 0.98 / 1.05 / 1.06)
Growth filter trades dev return for holdout return; no Calmar gain. Running total ~153 variants.

## 2026-11-17 refine.py regime-adaptive batch (user: "the regime keeps changing; adapt with deterministic rules"), 2 books pre-registered
Regime on each signal day: trend (NIFTYBEES > SMA200), breadth (Midcap 50 > SMA200), stress (NIFTYBEES 20d vol > its 252d median).
R1 calm bull -> r_all; R2 mixed bull -> 50/50 r_all + asset_trend; R3 calm bear -> asset_trend; R4 stressed bear -> gold/gilt trend, rest liquid.
Ladder fixed from principle before the run. g_regime (switch on label), g_regime_hold (switch after two signals in a row).
Result (full | dev | 2024-26), 0/2 pass:
 g_regime      19.5/-19.0/1.02 | 25.6/-19.0/1.34 | 3.9/-16.4/0.24
 g_regime_hold 16.5/-23.8/0.69 | 21.1/-23.8/0.89 | 4.6/-15.3/0.30
 (asset_only 11.9/-10.8/1.10 | 10.6/-10.8/0.98 | 15.7/-8.3/1.89: passes 2024-26 only)
Regime months dev R1 45 / R2 34 / R3 3 / R4 15; 2024-26 R1 12 / R2 9 / R3 4 / R4 9.
Mean monthly % by regime, r_all vs asset_only: R1 2.55 vs 1.21, R2 1.70 vs 0.92, R3 0.67 vs 0.56, R4 0.65 vs 0.68.
Regime switch cuts dev DD (-28.6 -> -19.0) but the stock book itself broke down in 2024-26. Hysteresis is worse. ~155 variants.

## 2026-11-17 diagnosis of g_regime 2024-26 (no new variant; reads results/refine/curves_g_.csv)
Sum of monthly % in 2024-26 by the label that governed the month (g_regime | r_all):
 R1 +2.8 | +4.9   R2 +19.9 | +22.6   R3 -3.4   R4 -6.3 | +8.3   (asset_only R1 +23.4, R4 +5.7)
1. R4 defence lost: R4 sleeve is gold+gilt trend; gold fell in the 2026 R4 months (Mar -7.9, Jun -9.9, Sep -4.5, Oct -5.2,
   Nov -2.9) while still above SMA200, so the trend rule kept it. March 2026: g_regime tracks gold (corr 0.70).
2. Missed rebounds: R4/R3 out of equity in Mar 2025 (r_all +9.8, g_regime -0.5) and Apr 2026 (+11.5 vs +0.9).
3. Switch did help once: Jan-Feb 2025 r_all -10.5/-7.8, g_regime +1.6/+1.4.
4. R1 stock book weak in calm bull 2025 (Jul -5.5, Aug -3.6); asset_only beat it in R1 by ~20 points.
5. 17 label switches in ~35 months: each switch sells stocks at the open after a down month (Mar 2 2026: -2.8% day).
Read: the ladder is a lagging bear filter; in 2024-26 bears were short V's, so it sold lows and bought back late.
2024-26 has now been inspected month by month: no longer usable as a holdout for any regime rule.

## 2026-11-17 fresh holdout 2010-04 to 2015-12 (ERA=early), pre-registered before any pre-2016 fetch
User chose a fresh holdout over more 2024-26 tuning. Same refine.py code and parameters, run once on
2010-04-01..2015-12-31 (data from 2006). Gate per book: Calmar >= 1.75 and CAGR >= 2x NIFTYBEES in this window.
Books: every non-fundamentals refine book (r_base, r_stop, r_filter, r_buffer, r_all, r_all_trend, r_all_half,
v_all15, v_all12, v_half15, asset_only, g_regime, g_regime_hold); 13 books, so one pass by luck is plausible.
f_* skipped (no 3-year Screener growth before 2018). Liquid/gilt = regular-plan NAVs (direct plans start 2013).
Survivorship: today's NSE list, delisted names missing; a pass is not trusted, a fail is decisive.
Result 2010-04-01..2015-12-31 (CAGR / max DD / Calmar; NIFTYBEES 7.46, so 2x = 14.92). 0/13 pass.
Stock coverage: 1,097 of 2,403 of today's names have any 2006-15 bar, 882 by 2010-04 (survivor list).
 r_base 22.9/-29.8/0.77   r_filter 21.5/-22.4/0.96   r_buffer 21.9/-30.8/0.71   r_stop 16.7/-35.7/0.47
 r_all 14.7/-29.0/0.51    r_all_trend 19.1/-19.6/0.97 r_all_half 13.4/-13.5/0.99 v_all15 13.7/-27.2/0.50
 v_all12 13.3/-22.4/0.59  v_half15 12.9/-12.1/1.07    asset_only 11.7/-5.0/2.34   g_regime 16.8/-12.7/1.32
 g_regime_hold 19.2/-13.4/1.44
Regime months R1 25 / R2 23 / R3 8 / R4 13.
Read: no book does both. asset_only clears Calmar (2.34) but not 2x Nifty; g_regime_hold clears 2x but Calmar 1.44.
Across three windows g_regime Calmar is 1.34 / 0.24 / 1.32 (dev / 2024-26 / early); asset_only 0.98 / 1.89 / 2.34.
The SMA100 stop hurts in every window (r_stop below r_base). ~168 variants.
