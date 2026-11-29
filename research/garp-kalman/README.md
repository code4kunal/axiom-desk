# GKP-D: GARP + Kalman Pullback, daily proxy

Source spec: `~/Downloads/gst/GARP_Kalman_Complete_Strategy.pdf` (21 Nov 2026).
Spec s13 says a backtest that cannot reproduce the exact data must carry another name and cannot
answer the original strategy's CAGR. **This is that proxy.** The spec strategy itself is
data-insufficient here (spec s23, last bullet).

## Data gaps (why this is a proxy)

| Spec needs | What exists | Effect |
|---|---|---|
| Hourly bars 2016+ | yfinance 1h: last 730 days only | Hourly trigger run on daily bars (spec variant F shape) |
| PIT consensus "expected quarterly profit" | none | Latest reported quarter NP > NP 3 quarters back (actuals, 45-day lag) |
| PIT PEG / vendor PEG | Screener.in annuals + quarters | PEG = P/E(TTM) / (100 x 3Y EPS CAGR) |
| Fundamentals from 2011 for a 2016 start | Screener annuals from FY2015 | 5Y growth needs 6 annuals: first window starts 2020-07 |
| PIT NSE master incl. delistings | today's EQUITY_L list | Survivorship bias; prior research: about +9 CAGR points on index lists |
| Nifty 500 TRI | NIFTYBEES adj close (Nifty 50) | Benchmark is Nifty 50 ETF |
| India VIX | not loaded | VIX veto omitted |
| Exact BigBeluga Pine support/box levels | port of the filter only (`swing.kalman`, len 50/150) | Support = slow Kalman line; bear box = fast < slow |
| Sector map | Nifty 500 industry only | Sector cap and sector-RS exit off for non-Nifty-500 names |
| Broker tariff | `run.india_fees` (rates UNVERIFIED) | STT 0.1% both sides, stamp, exch, GST, Rs 16 DP per sell, zero brokerage |

## Frozen rules (set before the first run)

- Screen: user's Screener query via `research/garp` `screen_row`, month-end close, effective next session.
- Watchlist: top 20 passers by 0.40 RS63 pct + 0.25 sales pct + 0.20 EPS pct + 0.15 (low PEG) pct.
  RS63 = (1+stock)/(1+Nifty)-1.
- Daily permission: Kfast(50) > Kslow(150), close > Kslow, close > EMA50,
  close > EMA200 or a 63-day high in the last 10 sessions, RS63 > 0.
- Trigger (daily stand-in for hourly): low <= ref < close for ref in {EMA20, Kfast}; close > Kfast;
  volume >= 1.2x prior-20 mean; liquid (`ok`: 20d median traded value >= Rs 2 cr, 252 sessions).
- Fill: next open + 0.15% slip; cancel if open > ref + 1.5 ATR14 (daily ATR, labelled).
- Stop: min(5-day low, Kfast) - 0.25 ATR14; skip if wider than 8%.
- Size: 0.75% equity risk; caps 7% name, 30% sector, 90% gross, 8% heat
  (heat = sum max(mark - stop, 0) x qty), 15 names, 5% of 20d median traded value;
  2 new per day, 3 per week, best score first. Capital Rs 10 lakh.
- Targets: TP1 = min(entry + 1.5R, prior 20-day high if >= entry + 1R), 40%; then stop to entry.
  TP2 = entry + 2.5R, 40% ("major resistance" omitted). Runner 20%: exit next open on close <
  EMA20 or < Kslow. Stop checked before targets within a bar.
- Exits (next open): Kfast < Kslow; 2 closes < EMA50; screen fail at month-end; RS63 vs sector
  median < 0 for 10 sessions; no TP1 by session 10 -> sell half, by session 20 -> sell rest.
  Gap through stop fills at the open.
- Market gate (new entries only): Nifty > EMA50 and (% above SMA50 >= 40% or rising over 5 days);
  vetoes: below EMA50 and EMA200, >60% decliners 3 days running, 252d new lows > new highs 5 days.
- Variants: A full, E no market gate, G no partial profits (TP1 touch still moves stop to entry,
  trail starts at TP1), H no quarterly-profit leg. B (screen-only equal weight) is the existing
  `technofunda` G book.
- Windows: dev 2020-07-01..2023-12-31; spent 2024-01-01..2026-11-13 (already inspected for GARP
  in earlier research, so not a holdout). Gate: mean position return > 0, CAGR > 20% and >= 2x
  Nifty, Calmar >= 1.75.

## Run

```bash
uv run --no-project --with-requirements $SSB/requirements.txt pytest -q -p no:cacheprovider
uv run --no-project --with-requirements $SSB/requirements.txt python gkp.py   # ~5 min
```

Engines imported from unmerged branches (`SSB`, `GARP`, `SWING` env vars override the paths).

## Results (run 2026-11-21, `python gkp.py`, log `results/run.log`, metrics `results/metrics.json`)

Net of fees + 0.15% slip per side. Nifty = NIFTYBEES: dev 24.63% CAGR / -16.1% DD / Calmar 1.53;
spent 6.34% / -15.2% / 0.42.

| Book | Window | CAGR % | Max DD % | Calmar | Positions | Win % | Mean ret % | Avg R | Exposure % | Gate |
|---|---|---|---|---|---|---|---|---|---|---|
| A full | dev | 1.04 | -2.31 | 0.45 | 84 | 45.2 | 0.62 | 0.05 | 4.7 | FAIL |
| A full | spent | -2.76 | -9.09 | -0.30 | 78 | 30.8 | -1.46 | -0.26 | 4.3 | FAIL |
| E no gate | dev | 1.58 | -2.30 | 0.69 | 111 | 42.3 | 0.73 | 0.05 | 6.2 | FAIL |
| E no gate | spent | -2.35 | -9.23 | -0.26 | 131 | 37.4 | -0.73 | -0.12 | 6.9 | FAIL |
| G no partials | dev | 1.44 | -4.76 | 0.30 | 85 | 40.0 | 0.85 | 0.12 | 6.9 | FAIL |
| G no partials | spent | -1.60 | -9.08 | -0.18 | 78 | 23.1 | -0.82 | -0.07 | 5.7 | FAIL |
| H no qtr gate | dev | 1.12 | -1.88 | 0.59 | 83 | 45.8 | 0.67 | 0.06 | 4.7 | FAIL |
| H no qtr gate | spent | -2.91 | -9.49 | -0.31 | 76 | 28.9 | -1.59 | -0.26 | 4.1 | FAIL |
| B screen-only EW (technofunda G) | dev | 41.73 | | 1.80 | | | | | | FAIL (1.69x) |

Reading: 0/4 pass. The pullback trigger fires ~2 times a month across a 20-name watchlist, so the
book sits ~95% in cash; per-trade edge is ~0R (dev) and negative (spent). Half the positions end
on the initial stop. Every timing layer subtracts from the plain GARP screen, the same finding as
the technofunda and GK books. Market gate and partials change little.

NOT RUN: gross-vs-net split, sensitivity grid (s17), walk-forward, block-bootstrap CIs, variants
C/D/F (F is this proxy's shape).

## Watchlist widened (user, 2026-11-21: "has to be entire stock spectrum")

`python gkp.py W U`, log `results/run_WU.log`, metrics `results/metrics_W_U.json`.
W = every GARP passer is on the watchlist (no top-20 cut). U = every liquid NSE stock, no
fundamental screen, entries prioritised by RS63 (spec rules otherwise unchanged).

| Book | Window | CAGR % | Max DD % | Calmar | Positions | Win % | Mean ret % | Avg R | Exposure % | Gate |
|---|---|---|---|---|---|---|---|---|---|---|
| W all passers | dev | 1.08 | -3.50 | 0.31 | 123 | 47.2 | 0.44 | 0.01 | 6.5 | FAIL |
| W all passers | spent | -0.05 | -5.32 | -0.01 | 148 | 42.6 | 0.02 | 0.01 | 9.5 | FAIL |
| U all NSE | dev | 3.17 | -9.84 | 0.32 | 432 | 48.1 | 0.39 | 0.09 | 26.2 | FAIL |
| U all NSE | spent | -4.83 | -19.24 | -0.25 | 289 | 37.4 | -0.70 | -0.13 | 19.5 | FAIL |

Reading: the top-20 cut was not what limited the book. W adds ~45% more trades and stays ~94%
cash. U is 4-5x more active, still averages ~0R per trade, and loses in 2024-26. The
pullback/reclaim entry with these exits has no edge on daily bars, whatever the universe.
