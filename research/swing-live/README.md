# Swing paper forward test (n8n + Dhan)

Paper-trades two swing books on NSE in the live market and posts every action to Telegram. **No orders are sent.**
You act on the alerts yourself in Dhan, or just watch the scorecard.

Why paper first: no swing book passed the backtest gate (research/swing-screeners/README.md). In dev 2016-23 the two books
below made +12.5% (SB4CEKN) and +9.6% (MIXRE) CAGR against Nifty's 14.6%, with drawdowns of -57% and -40%, and both lost or
were flat in 2024-26. A forward test is the only clean out-of-sample check left; treat it as a test, not a strategy.

## Books (rules identical to the backtest; code reuses `swing.py`)

| Book | Signal | Entry | Stop | Exit | Size |
|---|---|---|---|---|---|
| SB4CEKN | Stockbee 4% breakout: close/prev >= 1.04, volume > yesterday, volume > 100k; only while NIFTYBEES' Kalman Trend Levels (50/150) trend is up (variant 18) | 15:20 last price, signal day | day low | 5-session time exit at the close; once a close is +5% or more, exit at the next open after a close below EMA20 | 10% of book equity, 10 slots |
| MIXRE | Stockbee EP scan (+4%, volume > 3x 50-day average, >= 300k) + no 20% rally over 6 months + Nifty above a rising SMA50 | next open | day low | next open after a close below SMA20; EMA20 once +5% | 0.5% equity risk, cap 20%, 10 slots |

Universe: every NSE EQ stock with price >= Rs 50, 20-day median traded value >= Rs 2 cr, 252 bars of history.
Ties for slots go to the higher relative-strength rank. Costs: STT, stamp, exchange, GST, DP, 10 bp slippage each side.

## Schedule (n8n, weekdays, IST)

| Time | Job | Does |
|---|---|---|
| 09:20 | `open` | fills pending MIXRE entries at today's open (Dhan quote); skips any open at or below the stop |
| 15:20 | `close` | SB4CEKN scan on today's bar so far (Dhan quotes), paper buys at the last price, lists SB4CEKN positions to sell at today's close |
| 16:30 | `eod` | downloads final daily bars (yfinance), replays every open position through the backtest exit code, books closed trades, lists tomorrow's MIXRE entries |
| Fri 18:00 | `report` | per-book win rate and mean return against the backtest |

Exits are never stored: each EOD replays every open position from its entry bar with `swing.run_exit`, so the live exits
are the backtested exits. State lives in `state/` (`ledger.csv` open and pending, `closed.csv` closed trades, `hist.pkl`).

## Setup: one n8n for this and the options monitor

One n8n on the host runs both workflows: this one and `services/monitor/n8n-workflow.json` (axiom-monitor, branch
`claude/nifty-options-futures-wizard-8e56a8`). Both services bind 127.0.0.1, read the same Dhan variables and accept the
same `X-Monitor-Key`, so n8n needs one Header Auth credential and one Telegram credential.

| Service | Address | Start |
|---|---|---|
| axiom-monitor (options, every minute 09:15-15:30) | 127.0.0.1:8787 | `uv run axiom-monitor` (repo root of that branch) |
| swing-live (this folder, 4 jobs a day) | 127.0.0.1:8788 | `python serve.py` (this folder) |
| n8n | localhost:5678 | `npx n8n` |

1. Dhan: enable the Data API and generate an access token on web.dhan.co. It lasts 24 h; redo this each morning.
2. In one terminal, set the secrets yourself (never commit them), then start both services:

   ```bash
   export DHAN_CLIENT_ID=... DHAN_ACCESS_TOKEN=... MONITOR_KEY="$(openssl rand -hex 16)"
   ```

   ```bash
   python serve.py
   ```

   Run `uv run axiom-monitor` from the monitor's checkout in a second terminal with the same three variables.
   This folder needs pandas, numpy, yfinance and matplotlib (the research venv has them); optional `SWING_CAPITAL`
   (paper rupees per book, default 10 lakh) and `SSB` (engine path; defaults to the `magical-wiles-d22406` worktree).
3. Cache history once, outside 09:00-15:45 on a weekday (or any time at the weekend):

   ```bash
   python live.py bootstrap
   ```

4. Start n8n and import both workflows:

   ```bash
   npx n8n
   ```

   ```bash
   npx n8n import:workflow --input=research/swing-live/n8n/swing-paper.json
   ```

   Import `services/monitor/n8n-workflow.json` the same way from the monitor's checkout.
5. In http://localhost:5678 create two credentials, once:
   - **Header Auth** named `Axiom monitor key`: name `X-Monitor-Key`, value = your `$MONITOR_KEY`.
   - **Telegram** named `Telegram bot`: your BotFather token.

   Both workflows already reference these names. Set `SET_YOUR_CHAT_ID` on every Telegram node (@userinfobot gives
   your id), then activate both workflows.

Run any job by hand: `python live.py report`, or
`curl -s -X POST -H "X-Monitor-Key: $MONITOR_KEY" http://127.0.0.1:8788/job/report`.

## Limits

- The 15:20 bar is partial: volume is about 90-95% of the day's, so SB4CEKN fires slightly less often than in the backtest,
  and the paper entry is the 15:20 price, not the close.
- Daily history comes from yfinance (unofficial; NSE opens are suspect on about 6% of bars). Today's quotes come from Dhan.
- The machine must be on and awake at 09:20, 15:20 and 16:30. A missed EOD is caught up by the next EOD replay, but a
  missed 15:20 scan loses that day's SB4CEKN entries.
- Shortcut: the backtest engine is imported from the `magical-wiles-d22406` worktree (`SSB`); vendor it when that
  branch merges.
- The Kalman gate at 15:20 reads NIFTYBEES' partial bar (last price), the backtest its close; a flip near the line can differ.
- Holidays: jobs detect a day with no trades and do nothing.
- Under 30 closed trades per book the scorecard is noise; expect 6-8 weeks to reach that for SB4CEKN, longer for MIXRE.

## Tests

`python -m pytest -q test_live.py test_serve.py`: Dhan quote parsing, holiday detection, sizing, costs, slot picking, the three jobs
end to end on a synthetic market with Dhan and yfinance stubbed, zero-risk skips, the guards against partial bars, and the HTTP trigger's key check.
