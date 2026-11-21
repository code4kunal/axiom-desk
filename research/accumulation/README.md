# Accumulation at the bottom: does a volume profile tell a real bottom from a false one? (NSE, daily)

Pre-registered 2026-11-21, before any code or run. User brief 2026-11-21 (Nifty and ITC daily charts with a fixed-range volume
profile, the heaviest volume sitting near the low before a breakout): "check bottoms that can be real bottom, like check
accumulation numbers".

## Data and engine (reused)
`research/strong-stock-backtest` `run.prepare("nse_all")`: every NSE EQ stock listed today (yfinance daily bars), liquidity flag `ok`
(Rs 2 cr 20-day median traded value, price >= 50). Volume profile: its `hvrp.volume_profile` (daily-bar proxy: each bar's volume spread
evenly over its high-low range, 50 bins, 70% value area). Holdout data: the same engine with `ERA=early` (2010-2015).

## Event: a breakout from a base after a fall
At close t, for one stock, all on data up to t:
- Base = the 60 sessions t-60..t-1. Base high H = max high, base low B = min low over those bars.
- Fallen first: the close at t-60 is at least 20% below the highest close of the 250 sessions before t-60.
- A range, not a slide: H / B - 1 <= 25%, and the base low B was printed at least 10 sessions before t (no new low in t-10..t-1).
- Breakout: close[t] > H, and close[t-1] <= the base high as of t-1 (the first close above). Liquid on day t.
- Entry for outcomes: open of t+1. After an event, the stock's next event needs t >= this t + 60.

## Accumulation numbers (computed on the base bars t-60..t-1 only)
- POC position = (POC - B) / (H - B), from `hvrp.volume_profile`. Low = volume concentrated near the bottom.
- Up/down volume = volume on up closes / volume on down closes over the base.
- Base volume / prior volume = mean volume over the base / mean volume over the 60 sessions before it.
- ACC (pre-registered split): POC position <= 0.40 AND up/down volume >= 1.2. Everything else is NON.

## Outcomes (from the t+1 open, net of 0.45% round-trip costs)
- Return after 20, 60 and 120 sessions (close of session t+20, t+60, t+120). Events without 120 sessions of data after entry are dropped.
- Real bottom: no close below B in the 120 sessions after entry AND the 120-session return >= +20%.
- False bottom: a close below B within 120 sessions.

## Test and windows
- Dev: events with t in 2016-01-01..2023-12-31.
- Pass (fixed now): ACC beats NON on mean 120-session return by >= 3 percentage points, with the 95% bootstrap interval of the
  difference (10,000 resamples, seed 0) above 0, AND ACC's real-bottom rate is higher than NON's. Both must hold in dev.
- Only if dev passes: the 2010-2015 holdout (`ERA=early`) is opened once with the same rule. 2024-2026 is reported for information.
- Also reported, information only: the same split by terciles of each accumulation number alone, and by the Nifty Kalman trend at t
  (research/swing-screeners `kal_up` on NIFTYBEES).
- If it passes both, a trading book is pre-registered separately. Variant count: 1 (the ACC split); the terciles are descriptive.

## Known biases
Survivorship (today's listings: stocks that fell and never came back are partly missing, which flatters every bottom); daily-bar
volume profile, not tick data; yfinance volume; overlapping events across stocks in a crash (2020) are not independent, so the
bootstrap interval is optimistic.

## Results (run 2026-11-21, `python acc.py`, log `results/run_main.log`; no deviation from the rules above)

Dev 2016-2023, 1192 events (returns net, %):

| split | n | ret20 | ret60 | ret120 | median 120 | real bottom % | false bottom % |
|---|---|---|---|---|---|---|---|
| ACC | 227 | -0.08 | 3.38 | 7.55 | 5.02 | 25.11 | 27.31 |
| NON | 965 | 0.19 | 2.26 | 7.12 | 3.47 | 24.15 | 27.88 |

Verdict: ACC - NON = +0.43 pts, 95% CI [-3.56, +4.55]; real-bottom rate higher (25.1 vs 24.2). **FAIL** (needs >= 3 pts and
CI above 0). The 2010-2015 holdout stays closed.

Information only (descriptive, not tested):
- Dev terciles go against the hypothesis. POC position low / mid / high: ret120 3.61 / 7.11 / 10.91, real 21.8 / 22.8 / 28.5.
  Volume near the top of the base came before the better outcomes, not volume near the bottom. Up/down volume low / mid / high:
  4.28 / 7.25 / 10.08 (more up-day volume is better, as expected). Base volume / prior volume high: 4.32 (worst tercile; a
  volume surge inside the base came before weaker breakouts).
- Nifty Kalman at t, dev ret120: Nifty down & NON 10.94 (147), Nifty up & ACC 7.65 (205), Nifty down & ACC 6.55 (22),
  Nifty up & NON 6.43 (818).
- 2024-2026, 570 events: ACC 0.10 vs NON -2.79, diff +2.89, CI [-4.52, +11.01]; real-bottom rate 16.4 vs 12.7; false-bottom
  rate 37.0 vs 40.9. Same sign as dev, too wide to read anything into.

Conclusion: on NSE daily bars, the fixed-range volume profile's POC position does not separate real bottoms from false ones at
breakout. About one in four base breakouts after a 20% fall becomes a real bottom whatever the profile looks like. The charts
(Nifty, ITC) that prompted this are the winners; the study counts the losers with the same picture. Variant count: 1.

## Status: closed (2026-11-21)

The hypothesis failed on dev, so the 2010-15 holdout stays closed. No follow-up pre-registration: the up-day volume tercile that looked monotone on dev (4.28 / 7.25 / 10.08) reverses on 2024-26 (-1.24 / -2.41 / -3.60).
