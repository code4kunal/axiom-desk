# Techno-funda: GARP fundamentals pick, momentum times, Nifty Kalman gate (NSE)

Pre-registered 2026-11-21, before any code or run. User brief: "Maybe technofunda trades? With market gates", then
"Yes, pre-register and test it".

Why: across about 208 momentum variants (research/swing-screeners) nothing beat the Nifty in 2024-26. The one rule that did is
the GARP screen alone (research/garp, branch `claude/garp-screener-backtest-3fc2d0`): dev 2020-07..2023-12 CAGR 41.7% vs
NIFTYBEES 24.6%, Calmar 1.80 vs 1.53; 2024-26 (opened once) 15.9% vs 6.3%, Calmar 0.76 vs 0.42.

## Data and engine (reused, unchanged)
- Fundamentals and the PIT screen: `research/garp/garp.py` (Screener.in pages, 1,639 stocks; annual from FY2015, quarterly
  from about Sep 2023; public 60 days after FY end, 45 after quarter end). Read from that worktree (env `GARP`).
- Prices, NSE costs (STT, stamp, exchange, GST, DP, 10 bp slippage), liquidity flag `ok`, RS rank: `research/strong-stock-backtest`
  `run.prepare("nse_all")`. Monthly rebalance and between-rebalance exits: its `rotation.backtest(targets=..., stop=...)`.
- Bench and market gate source: NIFTYBEES (`P["bench"]`).

## Books
Every book: rebalance on the first session of each month at the open, from the screen and prices of the last session of the
prior month (signal day sd). Weight = 1 / max(N, 10) per name, so no name is above 10% and fewer than 10 names leave cash.
Up to 20 names, highest RS rank first. Cash earns nothing.

| Book | Picks at sd | Between rebalances (checked at each week's last close, sold next open) |
|---|---|---|
| G (baseline) | every liquid GARP passer, 1/N (research/garp variant 2, unchanged) | nothing |
| TF | GARP passer, liquid, close > SMA200, RS rank >= 0.70 | weekly close < SMA200 |
| TFKN | TF, and only while the Nifty Kalman trend is up at sd (else all cash) | weekly close < SMA200, or Nifty Kalman down: sell all |
| TFHKN | GARP passer, liquid, a new 126-session closing high on some day of the month ending sd, Nifty Kalman up | as TFKN |

- G must reproduce research/garp's 41.73% dev and 15.85% 2024-26 CAGR before any TF book is read; otherwise stop and find why.
- Nifty Kalman trend: Kalman Trend Levels [BigBeluga], short 50 > long 150 on NIFTYBEES closes
  (`research/swing-screeners/swing.kal_up`, variants 18-21 there).
- RS rank: the engine's 63/126-session relative-strength percentile.

## Windows and gate
- Dev: 2020-07-01 to 2023-12-31 (G's dev window; it has been used three times before, so this is not clean).
- 2024-01-01 to 2026-11-13: information only. It was opened once for G and then inspected, so it cannot confirm a rule.
  No clean holdout exists (5Y growth needs FY2015 + 5, so nothing before mid-2020). A book that looks good goes to paper trading.
- Main read, fixed now: a TF book is a lead only if it beats NIFTYBEES on both CAGR and Calmar in dev AND in 2024-26, and beats G's
  Calmar in both. The user's absolute gate (CAGR > 20% and >= 2x NIFTYBEES, Calmar >= 1.75) is reported too; position win is reported,
  not gated.
- Variant count here: 3 (TF, TFKN, TFHKN). G is a re-run, not a new variant.

## Known biases
Screener shows restated numbers, not the figures as first reported; no filing dates (fixed lags); today's listings only
(survivorship); universe = stocks liquid at some point since 2020; Rs 1,000 cr cap uses shares from latest FY profit / EPS.

## Results (run 2026-11-21, `python tf.py`, log `results/run.log`, metrics `results/metrics.json`)
G reproduces research/garp exactly (41.73% dev, 15.85% 2024-26), so the TF books were read.

| Book | Dev CAGR % | Dev max DD % | Dev Calmar | 2024-26 CAGR % | 2024-26 max DD % | 2024-26 Calmar | Avg names | Lead? |
|---|---|---|---|---|---|---|---|---|
| NIFTYBEES | 24.63 | -16.1 | 1.53 | 6.34 | -15.2 | 0.42 | | |
| G (baseline) | 41.73 | -23.2 | 1.80 | 15.85 | -21.0 | 0.76 | 25 / 49 | |
| TF | 25.84 | -19.1 | 1.35 | 17.58 | -23.5 | 0.75 | 7 / 14 | no: dev Calmar < Nifty |
| TFKN | 20.61 | -16.0 | 1.29 | 15.80 | **-11.3** | **1.40** | 6 / 10 | no: dev CAGR < Nifty |
| TFHKN | 22.54 | -14.3 | 1.58 | 8.46 | -16.0 | 0.53 | 7 / 9 | no: dev CAGR < Nifty, Calmar < G |

No TF book is a lead under the pre-registered read, and every book fails the user's absolute gate (2x Nifty: 49.3% dev, 12.7% 2024-26;
Calmar >= 1.75). Position win 50-57% throughout.

Read:
- The technical filters cost return: the plain GARP basket beats every timed version on dev CAGR and Calmar. SMA200 + RS >= 0.70 leaves
  about 6-7 names in dev, and the 10% cap per name then leaves roughly 30-45% in cash at rebalance. That cash drag likely explains much
  of the lost CAGR (UNVERIFIED: exposure was not measured). The cap was fixed in the pre-registration and not changed after the run.
- The Nifty Kalman gate does what it did on momentum: lower drawdown, lower return. In 2024-26 TFKN made the best risk-adjusted result
  in all this research (Calmar 1.40, max DD -11.3% vs Nifty -15.2%), but 2024-26 is not clean and its dev Calmar (1.29) is below both
  the Nifty and G, so it is not a rule.
- The fundamentals carry the edge; momentum timing on top does not add to it here. The case for paper trading is G (already running
  in research/garp basket.py), not a TF book.

## Variants 4-6: GARP + the stock's own Kalman crossover, pre-registered 2026-11-21 after the TF results, before any code or run
User brief 2026-11-21 (with a Nifty daily chart): the Kalman Trend Levels crossover "works beautiful on daily", build GARP around it,
with a proper crossover trail. Same indicator, defaults (short 50, long 150), on each stock's daily closes. Trade-based book like
research/garp variant 1 (`dip.portfolio`): 20 slots at 5% of equity, best RS rank first, NSE costs, cash only.
- Entry (all three): next open after the first close on which both hold: the stock passes the latest month-end GARP screen and is
  liquid, and its short Kalman > long Kalman. "First" = they did not both hold on the prior session (a stock already trending up when it
  joins the screen is bought the day it joins).
- GK, exit on the reverse crossover: next open after the first close with short < long, or after a failed month-end screen.
- GKF, faster trail: next open after the first close below the short Kalman line, or after a failed month-end screen.
- GKN, GK plus the Nifty gate: entries only while NIFTYBEES' short > long; open positions also exit at the next open after a NIFTYBEES
  close with short < long.
- The Kalman lines start at each stock's first traded close (Pine initialises on the first bar); a stock needs 150 sessions of history
  before its first signal.
- Read and windows as for TF: a lead only if it beats NIFTYBEES on CAGR and Calmar in dev and 2024-26 and beats G's Calmar in both.
  Variant count here: 6. Exposure and trade count are reported.
- Bias to keep in mind: the brief came from looking at a chart of 2025-26, which is inside the 2024-26 window.

## Variants 7-8: no trades in chop (ATR band), pre-registered 2026-11-21 while 4-6 were being coded, before any of their results
User brief 2026-11-21: "Can we somehow ignore the choppy market, no entry exit there?" A crossover whipsaws when the two lines
are close. Rule: a dead band of half the 200-session ATR (the indicator's own box height, `ta.atr(200) * 0.5`, Wilder RMA).
- GKB: as GK, but "up" needs short - long > 0.5 x ATR200 and the cross-down exit needs long - short > 0.5 x ATR200. Inside the band
  nothing changes: no entry, and an open position is kept.
- GKBN: GKB, plus the Nifty gate with the same band on NIFTYBEES (entries only while NIFTYBEES' short - long > 0.5 x its ATR200;
  exit all when NIFTYBEES' long - short > 0.5 x its ATR200).
- Everything else as GK (screen-fail exit, 20 x 5%, RS order). Variant count here: 8.

## Results, variants 4-8 (run 2026-11-21, `python gk.py`, log `results/run_gk.log`, metrics `results/metrics_gk.json`)
Deviation, logged by the run: the panel has no NIFTYBEES high/low, so GKBN's Nifty band uses a close-to-close ATR200 (Wilder) instead
of the true-range ATR the pre-registration names. Stock bands use true range as registered.

| Book | Dev CAGR % | Dev max DD % | Dev Calmar | Dev trades / win % / exposure % | 2024-26 CAGR % | 2024-26 max DD % | 2024-26 Calmar | Lead? |
|---|---|---|---|---|---|---|---|---|
| NIFTYBEES | 24.63 | -16.1 | 1.53 | | 6.34 | -15.2 | 0.42 | |
| G (GARP only) | 41.73 | -23.2 | 1.80 | | 15.85 | -21.0 | 0.76 | |
| GK (reverse cross) | 25.92 | -16.2 | 1.60 | 112 / 37.5 / 61 | -1.78 | -26.5 | -0.07 | no: loses 2024-26 |
| GKF (close < short line) | 10.01 | -9.3 | 1.08 | 159 / 37.7 / 22 | -2.14 | -12.1 | -0.18 | no |
| GKN (+ Nifty gate) | 23.61 | -12.9 | 1.83 | 110 / 41.8 / 55 | 3.49 | -17.3 | 0.20 | no: dev CAGR < Nifty |
| GKB (chop band) | 27.69 | -14.5 | **1.91** | 62 / 53.2 / 59 | 5.39 | -22.3 | 0.24 | no: 2024-26 CAGR < Nifty |
| GKBN (band + banded Nifty gate) | 24.18 | -13.7 | 1.77 | 72 / 50.0 / 54 | 8.66 | -12.3 | 0.71 | no: dev CAGR < Nifty by 0.45 pt, Calmar < G |

No book is a lead under the pre-registered read; all fail the absolute gate on 2x Nifty.
Read:
- The chop band works as intended: against GK it halves the trades (112 -> 62), lifts the win rate from 38% to 53% and dev Calmar from
  1.60 to 1.91, the first dev Calmar above 1.75 in this research. With the Nifty gate (GKBN) it is the only crossover book that beats the
  Nifty in 2024-26 (8.7% vs 6.3%, drawdown -12.3% vs -15.2%).
- The fast trail (GKF) is the clearest loser: it exits on ordinary noise, holds 22-30% of capital and gives up most of the trend.
- Every crossover book makes far less than plain GARP (41.7% dev). Exposure is 54-67%: a stock is held only between crossovers, so much
  of GARP's return is earned while these books wait in cash.
- GKBN is the closest to a usable rule, but it misses the registered read on both counts and was shaped by a 2025-26 chart, so it is a
  candidate for paper trading beside G, not a validated result.
