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
