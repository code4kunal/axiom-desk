# Swing options desk (`axiom-swing`)

NSE index and stock options, swing holds (days to a few weeks). Read-only, paper only: no order
endpoint exists in this code. Every number is computed in Python (`axiom_options.swing`, the
SSVI fit in `axiom_quant.surface`, metrics in `axiom_options.metrics`).

## Run

```bash
uv sync --python 3.12
uv run axiom-swing scan --snapshot services/monitor/snapshots/swing-synthetic.json   # no credentials
export DHAN_CLIENT_ID=... DHAN_ACCESS_TOKEN=...                                       # or DHAN_TOKEN_FILE
uv run axiom-swing scan --save-snapshot ~/swing-$(date +%F).json                     # live, saves a real snapshot
uv run axiom-swing watch --every 300                                                 # market hours only
uv run axiom-swing track 1        # paper-track idea #1 of the last scan; watch alerts its exits
uv run axiom-swing paper          # paper book with last mark
uv run axiom-swing untrack P1-11271525
```

Telegram (optional): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Console alerts always print.
State: `~/.axiom-monitor/swing.json` (last scan, paper book, alerts sent today) and
`~/.axiom-monitor/swing-iv.json` (one ATM IV per underlying per live day: the IV-rank history).
Config: `services/monitor/swing.example.json` (no secrets; ids and lots UNVERIFIED, see `_note`).

## What it computes

- Per underlying: SSVI slice per expiry in the 14-60 DTE window (max 2), ATM IV, term structure,
  25-delta risk reversal, RV 10/20/30, VRP = ATM IV - RV20, IV rank and percentile (NIFTY from
  India VIX 1y; others from the local ATM-IV history, reported once 20+ days exist), PCR (OI),
  max pain, OI and change-in-OI walls, a moving-average trend.
- Regime: VRP > 0 and IVR >= 40 (or no history) allows credit spreads and iron condors;
  VRP < 0 or IVR <= 25 allows debit spreads (trend-aligned) and calendars.
- Each structure: legs at chain mids, max profit/loss, breakevens, PoP at IV and at RV,
  EV at RV net of half-spreads, margin estimate, exit and adjustment plan.
  Rank = EV@RV / max loss; only positive EV is listed. Sellers are scored at the highest of
  RV10/20/30, buyers at the lowest, so an edge must survive the less favourable vol.

## Limits

- EV@RV assumes zero drift and RV as the forecast; it is a ranking device, not a backtest.
- Margin is max loss (credit) or debit, not NSE SPAN + exposure. UNVERIFIED.
- Calendar payoff uses the back leg at its entry IV and a +-6 sd grid.
- Posting these ideas publicly needs SEBI Research Analyst registration.
