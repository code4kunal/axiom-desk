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

## Known biases and limits
Survivorship (today's listings); daily bars for intraday rules (ORH, low of day: QMBO's day-t stop uses the final low, slightly optimistic);
5.8% of liquid dev bars open exactly at the prior close, so yfinance NSE opens are suspect and gap rules (QMEP, gap stops) are affected;
no catalyst, earnings, float or market-cap data (EP catalyst, Jeff Sun's float < 75M not applied); several thresholds UNVERIFIED (marked above);
Jeff Sun's entry trigger, 3-stop exits and sizing are paywalled, so JSHOT tests his screen and hard rules, not his full method.

## Variant count
7 variants added here (6 published books + 1 mix). Running total about 179.
