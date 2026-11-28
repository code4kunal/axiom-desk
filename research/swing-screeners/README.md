# Published swing-trader scans on NSE (Stockbee, Qullamaggie, Jeff Sun)

Pre-registered 2026-11-18, before any signal code was written or any result seen.
Variants 1-6 below; the mixed book (variant 7) is pre-registered in its own section after dev results.
Running total before this folder: ~172 variants (strong-stock-backtest + GARP threads).

## Data, engine, windows
- Prices: `nse_all` cache of `research/strong-stock-backtest` (`run.prepare("nse_all")`): every NSE EQ stock listed today
  (survivorship bias), yfinance daily, some split artefacts left after `run.clean`.
- Universe each day: the engine's `ok` mask (price >= Rs 50, 20-day median traded value >= Rs 2 cr, >= 252 bars of history).
- Costs: `run.MARKETS["india"]` (NSE delivery STT, stamp, exchange, GST, DP charge; 10 bp slippage each side). Capital Rs 1 cr, cash only.
- Dev 2016-01-01 to 2023-12-31. Holdout 2010-04-01 to 2015-12-31 (`ERA=early`), opened only for a book that passes the gate in dev.
  2024-01-01 to 2026-11 is spent (inspected month by month in earlier threads): reported for information only, never used to pick.
- Benchmark: NIFTYBEES total return over the same window (`dip.stats`).
- Size bucket: `dip.size_bucket` (daily rank by 20-day median traded value: L top 100, M 101-250, S 251-500, X below).

## Gate (user's, unchanged)
Position win rate > 80%; CAGR > 20% and >= 2x NIFTYBEES CAGR over the same window; Calmar >= 1.75;
a large/mid/small mix, read here as each of L, M and S >= 10% of positions.
A position split into legs (partial exit) counts once, won if its summed P&L after costs > 0.

## Daily-bar conventions (apply to every book)
- Indicators for a day-t entry use bars up to t-1, except where the entry is at the close of t (then bars up to t).
- Stop fills: open <= stop fills at the open (gap through); else low <= stop fills at the stop. Stop is checked before any target on the same bar.
- Ties for scarce slots: higher `rs_rank` first (engine default). A ticker already held is skipped.
- Signals with no stop distance (entry <= stop) are skipped.

## Public performance claims
All three traders have public CAGR or account-growth claims (Qullamaggie's account screenshots, Stockbee's and Jeff Sun's
statements). None can be checked from public data. This study does not try to verify them and does not use them.

## Sourced rules
Quotes are verbatim, fetched 2026-11-18. UNVERIFIED = no primary-source rule found; the value used is this study's choice.

### Stockbee (Pradeep Bonde), stockbee.blogspot.com
| Rule | Quote | Source |
|---|---|---|
| 4% breakout scan | "c/c1>=1.04 and v>v1 and v>100000" | [2017/01 simple scan](https://stockbee.blogspot.com/2017/01/a-simple-scan-to-find-big-winners.html) |
| Hold 3-5 days | "it should be bought for 3 to 5 day hold trade" | same |
| Close near high; prior bar narrow or negative | "stock should close near high", "prior to b/o day there should be a narrow range or negative bar" | same |
| Not extended | "stock should not be up 3 days in a row" | same |
| Entry day, exit day 3-5 | "I enter on first day of range expansion ... I exit on third to 5th day" (author reply) | [2014/01 momentum burst](https://stockbee.blogspot.com/2014/01/how-to-identify-good-momentum-burst-and.html) |
| Stop below breakout-day low | Q: "do you stop below the daily candle ...?" A: "Yes and yes." (author reply) | same |
| Quiet before burst | "preceded by a 3 plus days of period where there was no momentum burst" | [2014/01 A quality setup](https://stockbee.blogspot.com/2014/01/how-to-identify-a-quality-setup.html) |
| EP scan | "c/c1>1.04 and v>3*avgv50.1 and v>=300000"; avgv50 "calculated as of a day before today" (reply) | [2014/07 EP process flow](https://stockbee.blogspot.com/2014/07/my-process-flow-for-episodic-pivots-ep.html) |
| EP stop | "It is normally low of the EP day." (author reply) | same |
| EP drift length | "a rally lasting 2 to 3 months" (earnings EP) | [2010/02 what are EPs](https://stockbee.blogspot.com/2010/02/what-are-episodic-pivots-and-how-to.html) |
| EP catalyst / neglect | Catalyst list (earnings acceleration, guidance raised, ...) | [2007/07 EP catalysts](https://stockbee.blogspot.com/2007/07/episodic-pivot-catalysts.html) - not applied: no point-in-time event data |
| Position size | NOT FOUND - UNVERIFIED; engine default 10% x 10 slots used |  |

### Qullamaggie (Kristjan Kullamägi), [qullamaggie.com: 3 timeless setups](https://qullamaggie.com/my-3-timeless-setups-that-have-made-me-tens-of-millions/)
| Rule | Quote |
|---|---|
| Prior move | "A big move higher sometime in the past 1-3 months. This move can be anywhere from 30-100%+" |
| Consolidation | "orderly pullback and consolidation with higher lows and tightening range", "usually 2 weeks to 2 months", "surfs the rising 10- and 20-day" |
| Entry | "Enter on the opening range highs" (daily proxy below) |
| Stop | "Stop is always lows of the day and stop should not be wider than the ATR or ADR of the stock" |
| Exit | "sell 1/3 to 1/2 of the position after 3-5 days, and then move the stop to break even", "first CLOSE below the 10- day" |
| Size | "My risk on most trades is usually 0.25-1%", "Most of my positions are 10-20% of account size" |
| EP | "Gap up 10%+", "Big volume", "best if the stock has not rallied over the past 3-6 months", "The stop is at the lows of the day", "Trail your stop with the 10- or 20-day moving average" |
| EP growth/catalyst | "big growth numbers ... significant beat to analyst expectations" - not applied: no point-in-time earnings data |
| Scan universe (1/3/6-month top gainers, ADR >= 5%) | Not in his written post - secondary only ([sozai transcript](https://sozai.app/transcript/qullamaggie-swing-trading-school/), Substack summaries). ADR >= 5% UNVERIFIED |

### Jeff Sun (@jfsrev), [Substack: Complete Trader's Guide](https://jfsrev.substack.com/my-trading-tools-process-routine) (mostly paywalled)
| Rule | Quote | Source |
|---|---|---|
| "Hottest Stock" screen | TradingView screenshot: Perf 1M > 30%, Perf 1W -10% to 10%, Volatility 1W > 3%, Avg Volume 60D > 300K, Volume > 100K, Price > 1, Float < 75M, Mkt cap > 25M USD | [X post 2024-05-12](https://x.com/jfsrev/status/1789602959782977668) (read via api.fxtwitter.com) |
| Screen intent | "significant momentum over the past month ... consolidating within a defined range over the past week" | same |
| Strongest-mover screens | Finviz links: 1W > 20%, 1M > 30% (or 50%), 3M > 50%, 6M > 100%; cap > $300M, avg vol > 300K, cur vol > 100K, volatility month > 5% | [X post 2023-05-20](https://x.com/jfsrev/status/1659786288067928064) - not used (one Jeff Sun variant only) |
| Entry filters | "I do not enter trade if ATR% from 50-MA extension exceeds 4x multiples"; "will not enter a trade against its declining 200-MA"; "do not execute more than 3 new positions per session"; no entry without "substantial RVOL"; "do not enter trade if LoD already exceeds 60% ATR" | Substack ch. 6 (free headings) |
| Entry trigger, stop ("3-stop strategy"), exits, size | Paywalled - UNVERIFIED |  |

## Pre-registered books (variants 1-6)

**1. SB4 - Stockbee 4% breakout, raw scan.** Day t: c/c1 >= 1.04, v > v1, v > 100,000 shares. Buy next open (t+1).
Stop: low of day t (skip if open t+1 <= it). Exit: close of the 5th session counting the entry day. 10% x 10 slots.

**2. SBMB - Stockbee momentum burst, A-quality filter.** SB4 plus, on day t: close in the top 30% of the day's range (UNVERIFIED cut for "near high");
bar t-1 negative (c < c1) or narrower than its 20-day average range (UNVERIFIED cut for "narrow range");
not up 3 days in a row before t (not c[t-1] > c[t-2] > c[t-3] > c[t-4]); no |close-to-close| >= 4% on t-3..t-1. Entry, stop, exit, size as SB4.

**3. SBEP - Stockbee episodic pivot.** Day t: c/c1 > 1.04, v > 3 x mean volume of t-50..t-1, v >= 300,000. No catalyst filter (no data).
Buy next open. Stop: low of day t. Exit: close of the 60th session (2-3 month drift) or stop. 10% x 10 slots.

**4. QMBO - Qullamaggie breakout.** On t-1: ADR20 = mean(high/low - 1) over 20 bars >= 5% (UNVERIFIED); swing high H = max high of
t-40..t-1 sits 10-40 bars back (bar j); H >= 1.30 x min low of j-30..j (30%+ move); lows rising (min low of the second half of j+1..t-1 >
min low of the first half); tightening (high-low span of t-5..t-1 < span of j..j+4); close[t-1] > SMA20, SMA10 and SMA20 above their values 5 bars earlier.
Entry day t: buy stop at H, fill max(open, H) if high >= H. Stop: max(low of t, entry x (1 - ADR20)); if low of t < entry x (1 - ADR20), stopped at that cap the same day.
Exit: half at the close of the 3rd session after entry, then the other half's stop moves to entry; that half exits at the next open after the first close < SMA10.
Size: 0.5% equity risk / (entry - stop) per share, capped at 20% of equity; max 10 names.
Known bias: the day-t low is the final low, so the "low of day at entry" stop is slightly optimistic.

**5. QMEP - Qullamaggie episodic pivot.** Day t: open >= 1.10 x c[t-1]; v >= 3 x mean volume of t-50..t-1 (UNVERIFIED cut for "big volume");
c[t-1] <= 1.20 x c[t-127] (UNVERIFIED cut for "not rallied over 3-6 months"); close[t] > open[t] (daily proxy for holding above the opening range high).
Buy at the close of t. Stop: low of t. Exit: next open after the first close < SMA20. No partial. Size as QMBO.

**6. JSHOT - Jeff Sun "Hottest Stock" screen plus his entry hard rules.** On t-1: 20-bar return > 30%; 5-bar return in [-10%, +10%];
mean(high/low - 1) over the last 5 bars > 3%; mean volume over 60 bars > 300,000 and v[t-1] > 100,000; (close - SMA50) / ATR14 <= 4; SMA200 not below its value 20 bars earlier.
Float and market-cap filters not applied (no PIT data). Trigger day t (UNVERIFIED): close > max high of t-5..t-1 and v[t] >= 1.5 x mean volume of t-50..t-1
(RVOL, cut UNVERIFIED); close - low of t <= 0.6 x ATR14. Buy at the close of t, max 3 new per day.
Stop: low of t. Exit (UNVERIFIED): next open after the first close < SMA10. 10% x 10 slots.

## Tests
`test_swing.py`: each signal and exit rule on synthetic bars (fires on the textbook case, does not fire when one condition is broken),
leg merge for position win rate, mix check.

## Variant 7: MIX, pre-registered 2026-11-18 after the dev results of 1-6, before any MIX code or run
What dev showed (full table below): every 3-5 day burst book loses about 0.6-0.8% per trade after costs; the only books with a positive
mean trade are the volume-surge event books held for weeks (SBEP +0.71%, carried by a fat right tail; QMEP +1.01%, n=30).
QMEP's risk-based sizing kept drawdowns small; SBEP's fixed 10% slots with a 60-day hold did not (-61.6%).
- Scan: Stockbee EP (c/c1 > 1.04, v > 3 x mean volume of t-50..t-1, v >= 300,000) plus Qullamaggie's neglect filter (c[t-1] <= 1.20 x c[t-127]).
- Entry next open (Stockbee). Stop: low of day t (both). Exit: next open after the first close < SMA20 (Qullamaggie EP trail), no time stop.
- Size: Qullamaggie, 0.5% equity risk per trade, cap 20% of equity, max 10 names.
- One variant. Dev was used to choose it, so a dev pass alone proves nothing: it would need the 2010-15 holdout. Running total ~179.

## Variants 8-12 and the momentum gate, pre-registered 2026-11-19 after a testbed audit, before any code or run
Audit of the dev trade logs (variants 1-7) found two testbed biases, both against the books:
- QMBO books the worst intraday order. 212 of 658 dev trades (32%) were stopped on the entry day at -6.44% on average; 95% of those
  days opened below the pivot, so the low most likely came before the breakout and the stop was never live. (The limits note below
  called this "slightly optimistic"; for the cap case it is pessimistic.)
- Stockbee books enter one day late. His rule is "I enter on first day of range expansion" (sourced above); variants 1-3 bought the next
  open, which sat on average +0.77% (SB4), +0.67% (SBMB), +0.57% (SBEP) above the signal close.
- Also measured on dev (so variant 12 below is chosen with dev in view): MIX trades signalled with Nifty in an uptrend averaged +1.22%
  (n=740), the rest -0.76% (n=772).

Variants (each identical to its parent except the line given):
- 8 SB4C, 9 SBMBC, 10 SBEPC: entry at the close of signal day t (daily proxy for buying on the breakout day). Stop low of t, exits unchanged.
- 11 QMBOB (best-order bound): on a day that opens below the pivot, assume the low printed before the breakout. Stop = max(low of t, entry x (1 - ADR20)).
  Stopped on day t only if the close of t is below that stop (the close is certainly after the entry). Days that open at or above the pivot keep
  the worst-order rule. This is an upper bound on QMBO; if it fails, QMBO fails on daily data.
- 12 MIXR: MIX plus a Nifty trend filter: on day t, NIFTYBEES close > its SMA50 and SMA50 > SMA50 ten bars earlier. Market-trend filters are
  common practice for both traders, but no quote is in hand: UNVERIFIED.

Momentum gate (user decision 2026-11-19, applies to every swing book here, 1-12): the win > 80% test is dropped for this family, which wins on
payoff, not hit rate. Replaced by mean position return after costs > 0. Kept: CAGR > 20% and >= 2x NIFTYBEES CAGR, Calmar >= 1.75, L/M/S mix.
Variants 1-7 are re-scored under this gate from their existing dev trades; nothing about them is re-run.

Holdout: a book that passes the momentum gate in dev gets one `ERA=early` (2010-15) run, scored on the same gate, before any further change.
Running total: 5 variants added, about 184.

## Variant 13: PYR (trade management), pre-registered 2026-11-19 while 8-12 were running, before any of their results were seen
User brief 2026-11-19: small losers, large winners, book small profits, top up winners while the trend is hot.
- Scan and entry: MIXR (variant 12) signal on day t, buy at the next open.
- Small losers: initial stop = max(low of t, entry x (1 - ADR20 of t)), so the loss is capped at about 1 ADR (Qullamaggie: "stop should
  not be wider than the ATR or ADR"). Skip if entry <= stop. Stop fills as in the daily-bar conventions.
- Book small profits: when the high reaches entry + 1R (R = entry - initial stop), sell 1/3 at max(open, entry + 1R); stop on the rest
  moves to entry (breakeven). Same bar as a stop: the stop is taken first.
- Top up winners (only after the 1/3 is booked): when a close is a new 20-session closing high and above SMA10, buy 0.5 x the initial
  share count at the next open, unless that open is at or below the stop. At most 2 adds, at least 5 sessions apart. After each add the
  stop on the whole position rises to the lowest low of the last 5 sessions (never lowered). Each add is capped so the position stays
  <= 30% of equity, and by cash.
- Large winners: everything left exits at the next open after the first close below SMA20. No time stop.
- Size: 0.5% equity risk on the initial unit, cap 20% of equity, max 10 names. Position win rate and return count the adds.
- Gate: the momentum gate above. Running total: 6 variants added, about 185.

## Variants 14-17: +5% then EMA20 exit, pre-registered 2026-11-19 after the results of 8-13, before any code or run
User brief 2026-11-19: once a trade is more than 5% up, close it only on a daily close below the 20 EMA.
- Arming: the first close >= entry x 1.05 arms the trade. From that close on, the parent's time stop and trail no longer apply; the
  position exits at the next open after the first close below EMA20 (EMA of closes, span 20, adjust=False). The initial stop (low of t)
  stays live throughout; it is not moved.
- Before arming, the parent's exits are unchanged.
- Applied to the four parents with a time stop or trail and a positive or near-flat dev result: 14 SB4CE (SB4C), 15 SBMBCE (SBMBC),
  16 SBEPCE (SBEPC), 17 MIXRE (MIXR). Entry, stop, size, gate unchanged (momentum gate).
- Dev was used to choose the parents, so a dev pass needs the 2010-15 holdout. Running total: 10 variants added, about 189.

## Variants 18-21: Kalman Trend Levels as a "no momentum" gate, pre-registered 2026-11-20 after the results of 14-17, before any code or run
User brief 2026-11-20: use Kalman Trend Levels [BigBeluga] to find when not to trade momentum.
- Source: [TradingView DZo2pzhg](https://www.tradingview.com/script/DZo2pzhg-Kalman-Trend-Levels-BigBeluga/) (open source,
  CC BY-NC-SA 4.0; personal research only). The Pine was read from the mirror at
  [indie-script.github.io](https://indie-script.github.io/indicators/KalmanFilter%20lite); that it matches TradingView's current version is UNVERIFIED.
- Filter, as published: `estimate` starts at the previous close; each bar `gain = P / (P + 0.01*L)`, `estimate += gain * (close - estimate)`,
  `P = (1 - gain) * P + 0.1 / L`, P starts at 1. Short L = 50, long L = 150 (defaults). Trend up = short > long. The ATR boxes, labels and
  retest marks are drawing only and not used.
- Note: P converges to a constant whatever the prices, so the filter becomes a fixed-weight EMA (gain about 0.061 for L = 50, about
  0.021 for L = 150, roughly EMA 32 vs EMA 95 of closes). This is a slow trend crossover, not an adaptive filter.
- Gates, read at the signal-day close t (no look-ahead), applied to entries only (exits unchanged):
  - KN, market: NIFTYBEES short Kalman > long Kalman. No new momentum entries while the Nifty trend is down.
  - KS, stock: the stock's own short Kalman > long Kalman.
- Books: 18 SB4CEKN, 19 SB4CEKS (parent SB4CE), 20 SBEPCEKN, 21 SBEPCEKS (parent SBEPCE). They are the two best dev parents without a
  regime filter. MIXRE already has a Nifty filter and is left out. Entry, stop, size and gate are unchanged (momentum gate).
- Also reported, information only and not a test: the parents' dev trades split by KN and KS state at the signal. This split is
  ex post, so it can describe but cannot choose a rule.
- Dev chose the parents, so a dev pass needs the 2010-15 holdout. Running total: 14 variants added, about 193.

## Variants 22-25: exit changes, pre-registered 2026-11-21 after the exit diagnostic, before any code or run
User brief 2026-11-20 ("are we booking early?"). The diagnostic found half of SB4CE's trades leave on the 5-session time exit at -0.84%,
and the EMA20 trail gives back about 17 points on the runs that reach +20%. Two changes, each tested alone and together:
- H (longer hold): the 5-session time exit becomes 20 sessions. Everything else unchanged: the day-low stop, and arming at +5% to the
  EMA20 exit.
- W (wide trail on big runs): once armed, the first close >= entry x 1.20 switches the exit from EMA20 to the next open after a close
  below SMA50 (simple mean of 50 closes). Exit reason `trail_wide`. The initial stop stays live.
- Books, all on the Kalman-gated parents (entry, stop, size and gate unchanged, momentum gate): 22 SB4CEKNH (H), 23 SB4CEKNW (W),
  24 SB4CEKNHW (H + W), 25 SBEPCEKNW (W; SBEPCEKN's 60-day hold almost never fires, 30 of 9,723 signals, so H does not apply).
- The diagnostic used the same dev data, so a dev pass needs the 2010-15 holdout. Running total: 18 variants added, about 197.

## Variants 26-39: every screener with the reformed exit, pre-registered 2026-11-21 while 22-25 were running, before any of their results
User brief 2026-11-21: rerun all the screeners once the exit is reformed.
- Exit choice, fixed now: of H, W and H + W on SB4CEKN (22-24), take the one with the highest dev Calmar. If none beats SB4CEKN's
  Calmar (0.22), the reformed exit is the current one (+5% arms EMA20) with no H or W.
- The exit applied to each screener: its own pre-arming exit (time stop or trail, as in its corrected parent), +5% arms EMA20, plus W
  if chosen. H changes only the 5-session books (SB4, SBMB); the 60-session SBEP hold and the trail books are left as they are.
- Screeners and entries (the corrected entries from variants 8-12): SB4, SBMB and SBEP at the signal close; QMBO at the pivot with the
  best-order upper bound (QMBOB); QMEP and JSHOT at the signal close; MIX at the next open.
- Each runs twice, without and with the Nifty Kalman gate (KN): 7 screeners x 2 = 14 books, named `R<screener>` and `R<screener>KN`
  (RSB4, RSBMB, RSBEP, RQMBO, RQMEP, RJSHOT, RMIX). Size and the gate as in each parent (momentum gate).
- MIXR's SMA50 Nifty filter is not added: KN is the market gate here. Books already run (SB4CEKN, SBEPCEKN) re-appear only where W or
  H changes them.
- Dev chose every piece, so any pass needs the 2010-15 holdout. Running total: 32 variants added, about 211.

## Results (run 2026-11-18, `python swing.py`; metrics in `results/metrics_main.json`) - every book FAILS the gate in dev

### Dev 2016-01-01 to 2023-12-31
| Book | Positions | Win % | Avg win / loss % | PF | CAGR % | Nifty CAGR % | Max DD % | Calmar | L/M/S/X % | Gate fails |
|---|---|---|---|---|---|---|---|---|---|---|
| SB4 | 4564 | 36.4 | 6.86 / -5.15 | 0.77 | -37.82 | 14.63 | -97.82 | -0.387 | 16/38/34/11 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| SBMB | 4062 | 39.0 | 5.93 / -4.8 | 0.83 | -28.61 | 14.63 | -94.32 | -0.303 | 19/37/33/11 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| SBEP | 691 | 27.9 | 24.72 / -8.6 | 1.07 | 3.61 | 14.63 | -61.64 | 0.058 | 16/35/36/14 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| QMBO | 658 | 25.4 | 8.53 / -4.81 | 0.85 | -3.95 | 14.63 | -39.77 | -0.099 | 7/27/44/21 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| QMEP | 30 | 33.3 | 14.81 / -5.89 | 1.14 | 0.17 | 14.63 | -6.06 | 0.028 | 3/17/53/27 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| JSHOT | 50 | 10.0 | 16.17 / -2.88 | 0.6 | -0.62 | 14.63 | -8.16 | -0.077 | 16/52/22/10 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| MIX | 1512 | 32.9 | 10.72 / -4.94 | 1.03 | 2.0 | 14.63 | -43.55 | 0.046 | 19/34/35/13 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |

### 2024-01-01 to 2026-11 (spent window, information only)
| Book | Positions | Win % | Avg win / loss % | PF | CAGR % | Nifty CAGR % | Max DD % | Calmar | L/M/S/X % | Gate fails |
|---|---|---|---|---|---|---|---|---|---|---|
| SB4 | 1712 | 38.0 | 6.68 / -5.46 | 0.74 | -41.6 | 6.34 | -81.15 | -0.513 | 10/14/34/42 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| SBMB | 1608 | 36.2 | 5.9 / -5.21 | 0.62 | -50.76 | 6.34 | -88.87 | -0.571 | 12/15/33/40 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75 |
| SBEP | 274 | 21.2 | 27.31 / -8.63 | 0.88 | -4.45 | 6.34 | -56.76 | -0.078 | 5/12/31/52 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| QMBO | 381 | 19.9 | 7.78 / -4.7 | 0.6 | -20.75 | 6.34 | -54.29 | -0.382 | 7/10/23/59 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| QMEP | 64 | 46.9 | 13.54 / -6.31 | 1.58 | 3.85 | 6.34 | -4.95 | 0.778 | 0/3/28/69 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| JSHOT | 26 | 26.9 | 9.6 / -2.64 | 1.33 | 0.58 | 6.34 | -2.81 | 0.205 | 0/4/65/31 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |
| MIX | 625 | 28.0 | 11.94 / -5.19 | 0.87 | -5.26 | 6.34 | -34.53 | -0.152 | 4/14/28/55 | win>80, cagr>20, cagr>=2x_nifty, calmar>=1.75, mix |

Holdout 2010-15 (`ERA=early`): NOT opened. No book passed dev (pre-registered rule).

Read:
- No book comes near the gate. Best position win rate is 39% (SBMB); the gate asks for > 80%. These are low-win, right-tail systems by design
  (the traders say so: stops at the day's low, profits from a few big moves), so the win gate alone rules the whole family out.
- 3-5 day bursts (SB4, SBMB) lose about 0.6-0.8% per position after about 0.45% round-trip costs and run to -94..-98% drawdowns at 10% x 10 slots.
  Losses are spread across thousands of trades: only 2 SB4 trades exceed +/-40%, carrying 1% of P&L, so this is not a split-artefact effect.
- Event books held for weeks (SBEP, QMEP, MIX) have a positive or flat mean trade but CAGR 0-4% in dev against the Nifty's 14.6%.
- Few signals in the strict books: QMEP 30 and JSHOT 50 positions in 8 years. Of 297 liquid >= 10% gap-ups in dev, the green-day proxy for
  "holds the opening range high" removes 70%.
- Bugs found and fixed before this table (tests added, each shown failing on the old code): a partial exit on an odd share count left one share
  open forever and blocked the ticker; QMBO could enter with zero stop distance; gate booleans were written to JSON as the string "False".

## Results, variants 8-12 and the re-score (run 2026-11-19, `python swing.py SB4C SBMBC SBEPC QMBOB MIXR`, log `results/run_8_12.log`)
Momentum gate (mean position return > 0, CAGR > 20% and >= 2x Nifty, Calmar >= 1.75, L/M/S mix). Dev 2016-23, Nifty CAGR 14.63%.

| Book | Fixes | Win % | Mean ret % | CAGR % | Max DD % | Calmar | Gate |
|---|---|---|---|---|---|---|---|
| SB4C | SB4 entry at signal close | 41.1 | -0.07 | -6.91 | -73.6 | -0.09 | FAIL |
| SBMBC | SBMB entry at signal close | 42.5 | -0.03 | -3.88 | -69.2 | -0.06 | FAIL |
| SBEPC | SBEP entry at signal close | 28.6 | +2.03 | +12.73 | -53.4 | 0.24 | FAIL |
| QMBOB | QMBO best intraday order (upper bound) | 35.6 | +0.38 | +7.90 | -14.6 | 0.54 | FAIL (mix too) |
| MIXR | MIX + Nifty trend filter | 34.5 | +1.01 | +9.76 | -43.3 | 0.23 | FAIL |

Re-scored under the momentum gate from their saved dev trades, 1-7 still all fail: SBEP, QMEP and MIX now clear mean return > 0, but none
clears CAGR > 20%, 2x Nifty or Calmar. Spent window 2024-26 (information only): all five negative, best QMBOB -1.64% vs Nifty +6.34%.
PYR (variant 13, run `python swing.py PYR`, log `results/run_13.log`): win 27.4%, mean ret -1.62%, CAGR -9.64%, max DD -67.7%, Calmar -0.14:
FAIL, and worse than its parent MIXR (+9.76%). 1,310 of 1,637 positions (80%) ended on the stop; avg win +5.4%, avg loss -4.3%, payoff 1.26.
The 1-ADR stop sits inside the normal range of a stock that just gapped 4%+ on 3x volume, so most trades are shaken out before the trend
starts; the 1/3 booked at +1R then trims the few that do run. Spent 2024-26: -6.15% vs Nifty +6.34%.
Read: the two testbed fixes were real and large (SB4 -37.8% -> -6.9% CAGR; QMBO -4.0% -> +7.9% at best), but they move these books from
losing to roughly flat-to-index, not to an edge. No holdout opened.

## Results, variants 14-17 (+5% then EMA20 exit; run 2026-11-19, `python swing.py SB4CE SBMBCE SBEPCE MIXRE`, log `results/run_14_17.log`)
Dev 2016-23, Nifty 14.63%. Parent in brackets.

| Book | Win % | Avg win | Avg loss | Mean ret % | CAGR % | Max DD % | Calmar | Gate |
|---|---|---|---|---|---|---|---|---|
| SB4CE | 35.6 (41.1) | +10.5 (+6.5) | -4.7 (-4.6) | +0.71 (-0.07) | +13.04 (-6.91) | -61.1 (-73.6) | 0.21 | FAIL |
| SBMBCE | 37.6 (42.5) | +8.5 (+5.6) | -4.3 (-4.2) | +0.49 (-0.03) | +8.68 (-3.88) | -57.6 (-69.2) | 0.15 | FAIL |
| SBEPCE | 38.3 (28.6) | +15.0 (+27.1) | -7.4 (-8.0) | +1.21 (+2.03) | +11.88 (+12.73) | -55.8 (-53.4) | 0.21 | FAIL |
| MIXRE | 34.1 (34.5) | +13.5 (+13.0) | -5.2 (-5.3) | +1.16 (+1.01) | +9.62 (+9.76) | -39.6 (-43.3) | 0.24 | FAIL |

Spent 2024-26 (Nifty +6.34%): SB4CE -8.28, SBMBCE -22.57, SBEPCE -12.51, MIXRE -0.04.
Read: on the 5-day burst books the rule does what it is meant to: average winner +6.5% -> +10.5%, mean trade turns positive, SB4 goes from
-6.9% to +13.0% CAGR. On SBEPC it cuts winners (EMA20 exits earlier than the 60-day hold: avg win +27% -> +15%), and on MIXR it is close to a
no-op (SMA20 -> EMA20). None reaches the index in dev, drawdowns stay at -40% to -61%, and every book loses in 2024-26. No holdout opened.

## Results, variants 18-21 (Kalman Trend Levels gate; run 2026-11-20, `python swing.py SB4CEKN SB4CEKS SBEPCEKN SBEPCEKS`, log `results/run_18_21.log`)
Dev 2016-23, Nifty 14.63%. Parent in brackets.

| Book | Trades | Win % | Mean ret % | CAGR % | Max DD % | Calmar | Exposure % | Gate |
|---|---|---|---|---|---|---|---|---|
| SB4CEKN | 1703 (2230) | 34.2 | +0.85 (+0.71) | +12.45 (+13.04) | -56.7 (-61.1) | 0.22 | 70 (88) | FAIL |
| SB4CEKS | 2118 (2230) | 35.5 | +0.92 (+0.71) | +18.86 (+13.04) | -61.2 (-61.1) | 0.31 | 87 (88) | FAIL |
| SBEPCEKN | 849 (1075) | 37.3 | +1.91 (+1.21) | +17.53 (+11.88) | -43.6 (-55.8) | 0.40 | 75 (92) | FAIL |
| SBEPCEKS | 966 (1075) | 36.7 | +1.86 (+1.21) | +15.50 (+11.88) | -40.1 (-55.8) | 0.39 | 87 (92) | FAIL |

Spent 2024-26 (Nifty +6.34%), parent in brackets: SB4CEKN -3.37 (-8.28), SB4CEKS -7.18, SBEPCEKN -2.11 (-12.51), SBEPCEKS -13.60.
Split of the parents' trades by state at the signal (information only, `python kalman_split.py`, log `results/kalman_split.log`), dev mean
return per trade: SB4CE KS down -0.31% (245 trades) vs up +0.83%; SBEPCE KS down -0.40% (278) vs up +1.77%; KN down +0.53 / +0.66% vs up
+0.77 / +1.42%. In 2024-26 every state loses except as noted above.
Read: both gates raise the mean trade and three of four raise CAGR, so "stock below its own Kalman trend" and "Nifty Kalman down" do mark
worse momentum trades. The Nifty gate is the better risk-off switch: it cuts exposure about 18 points, drawdown 4-12 points, and most of the
2024-26 loss. Neither turns a book into an edge: best dev CAGR 18.9% vs a 29.3% bar (2x Nifty), Calmar at most 0.40 vs 1.75. No holdout opened.

## Exit diagnostic (information only, 2026-11-20, `python exit_diag.py SB4CE SBEPCEKN MIXRE`, log `results/exit_diag.log`)
Every dev signal before the slot limit, net of 0.45% costs. The slot limit is not hurting: all SB4CE signals average +0.57% against
+0.71% for the trades the portfolio took, and the top-RS decile averages +1.41%.
- SB4CE: half the trades (15,291 of 30,550) leave on the 5-session time exit at -0.84% on average, after a +1.7% average peak.
  8,249 hit the day-low stop (-5.68%), and 7,010 arm and ride EMA20 (+11.0%, peak +22.3%).
- Winners keep about 56% of their peak close in all three books. The trades that reached +20% (8% of SB4CE, 17% of SBEPCEKN) peaked
  near +43% and left near +26%, so EMA20 gives back about 17 points on the big runs.
- After an exit, the stock gains a further +4 to +7% over 60 sessions, whatever the exit reason, stops included. That looks like the
  market's drift (no baseline was computed: UNVERIFIED), not a sign that one exit is early.
Read: the time exit and the day-low stop drive the low CAGR, not early profit taking. The trail on big winners costs some upside.

## Results, variants 22-25 (exit changes; run 2026-11-21, `python swing.py SB4CEKNH SB4CEKNW SB4CEKNHW SBEPCEKNW`, log `results/run_22_25.log`)
Dev 2016-23, Nifty 14.63% (2x = 29.26%). Parent: SB4CEKN 12.45% CAGR, Calmar 0.22; SBEPCEKN 17.53%, 0.40.

| Book | Trades | Win % | Mean ret % | CAGR % | Max DD % | Calmar | Spent 2024-26 CAGR % | Gate fails |
|---|---|---|---|---|---|---|---|---|
| SB4CEKNH (20-session hold) | 1096 | 32.8 | +0.75 | 6.89 | -49.7 | 0.14 | +5.27 | cagr>20, 2x, calmar |
| SB4CEKNW (SMA50 after +20%) | 1455 | 32.0 | +0.51 | 6.85 | -58.8 | 0.12 | -1.70 | cagr>20, 2x, calmar |
| SB4CEKNHW (both) | 883 | 31.4 | +1.25 | 11.46 | -52.8 | 0.217 | +0.66 | cagr>20, 2x, calmar |
| SBEPCEKNW (SMA50 after +20%) | 678 | 37.2 | +3.09 | **23.52** | -42.5 | **0.55** | **+7.16** | 2x, calmar |

Exit choice for 26-39 (rule above): best of 22-24 is HW at Calmar 0.217, below SB4CEKN's 0.219, so the reformed exit stays +5% arms
EMA20, no H, no W. On SB4CEKN the longer hold and the wide trail each cut CAGR (slots stay busy with trades that go nowhere).
SBEPCEKNW is the best book in this study so far: it clears CAGR > 20% and beats the Nifty in 2024-26 (+7.2% vs +6.3%), but fails 2x
Nifty and Calmar (0.55 vs 1.75). It was not picked by the pre-registered rule; it is a lead for a new pre-registration, not a result.

## Results, variants 26-39 (every screener, reformed exit; run 2026-11-21, log `results/run_26_39.log`)
Dev 2016-23, Nifty 14.63%. RSB4 = SB4CE, RSBMB = SBMBCE and RSBEP = SBEPCE were already run (not re-run). RSB4KN and RSBEPKN reach the
gate through the new exit-spec path and reproduce SB4CEKN and SBEPCEKN exactly (same trades, CAGR and drawdown): a consistency check.
11 of the 14 pre-registered books were run, as the other 3 are identical to earlier books, so the running total is about 208, not 211.

| Screener | No gate: CAGR % / Max DD % / Calmar | With Nifty Kalman gate: CAGR % / Max DD % / Calmar | Spent 2024-26 CAGR %, no gate / gate |
|---|---|---|---|
| SB4 (4% breakout) | 13.04 / -61.1 / 0.21 | 12.45 / -56.7 / 0.22 | -8.28 / -3.37 |
| SBMB (momentum burst) | 8.68 / -57.7 / 0.15 | 11.91 / -50.2 / 0.24 | -22.57 / -15.99 |
| SBEP (episodic pivot) | 11.88 / -55.8 / 0.21 | 17.53 / -43.6 / 0.40 | -12.51 / -2.11 |
| QMBO (Qullamaggie breakout, best order) | 10.56 / -16.6 / 0.64 | 9.41 / -14.4 / 0.65 | -4.36 / +1.66 |
| QMEP (Qullamaggie EP, 30 / 17 trades) | 0.16 / -6.1 / 0.03 | 0.21 / -4.0 / 0.05 | +3.48 / +4.22 |
| JSHOT (Jeff Sun, 50 / 41 trades) | -1.02 / -8.9 / -0.11 | -0.71 / -6.7 / -0.11 | +0.62 / +0.56 |
| MIX (EP + neglect) | 0.94 / -42.1 / 0.02 | 2.71 / -34.4 / 0.08 | -10.81 / +4.65 |

Every book FAILS the gate in dev (best CAGR 17.5%, best Calmar 0.65; the bar is 29.3% and 1.75). No holdout opened.
Read: the Nifty Kalman gate is the one change that helps across the board: it cuts drawdown on all seven screeners and turns the
2024-26 loss into a smaller loss or a gain on six of seven. The +5%/EMA20 exit helps the 5-day bursts and hurts the trail books
(QMEP, JSHOT, MIX barely change or get worse). QMBO stays the smoothest (drawdown -14 to -17%) but makes about 10% a year.

## Known biases and limits
Survivorship (today's listings); daily bars for intraday rules (ORH, low of day: QMBO's day-t stop uses the final low, slightly optimistic);
5.8% of liquid dev bars open exactly at the prior close, so yfinance NSE opens are suspect and gap rules (QMEP, gap stops) are affected;
no catalyst, earnings, float or market-cap data (EP catalyst, Jeff Sun's float < 75M not applied); several thresholds UNVERIFIED (marked above);
Jeff Sun's entry trigger, 3-stop exits and sizing are paywalled, so JSHOT tests his screen and hard rules, not his full method.

## Variant count
36 variants added here (6 published books, MIX, 5 testbed fixes / regime filter, PYR, 4 x +5%/EMA20 exit, 4 x Kalman gate,
4 x exit changes, 11 reformed screener books run). Running total about 208.
