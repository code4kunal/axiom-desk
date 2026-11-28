# NSE screener + next-day alerts (Zerodha Kite)

> Part of axiom-desk. Install once from the repo root: `uv sync --all-packages --group research`, then run
> commands here as `uv run python bot.py ...` instead of `.venv/bin/python bot.py ...`. The venv/pip steps below are historical.

Alerts by default. Dhan Super Orders are paper-logged unless you explicitly go live (see Dhan below).

## Setup (once)
1. Create a Kite Connect app at developers.kite.trade (Connect plan, ₹500/mo, includes live + historical data).
   Set its redirect URL to anything, e.g. `http://127.0.0.1/`.
2. Telegram: make a bot with @BotFather, get your chat id.
3. Put these in your shell profile (never in this folder):
   ```
   export KITE_API_KEY=...  KITE_API_SECRET=...
   export TELEGRAM_BOT_TOKEN=...  TELEGRAM_CHAT_ID=...
   ```
4. Forex: free key at twelvedata.com → `export TWELVEDATA_API_KEY=...` (live WebSocket: Grow plan $29/mo lists "8 trial" WS credits).
5. `python3 -m venv .venv && .venv/bin/pip install kiteconnect pandas pyyaml pytest websocket-client`

## Daily
| When (IST) | Command | What |
|---|---|---|
| ~08:45 | `.venv/bin/python bot.py login` | open URL, log in, paste `request_token` from redirect URL (token expires daily) |
| 09:20:30 | `.venv/bin/python bot.py strongstart` (`--or-minutes 15` → run 09:30:30) | strong start (minor gap up, green high-rvol first candle) → setup moves to opening-range high/low; weak open → `skipped` |
| right after | `.venv/bin/python bot.py watch` | live LTP feed for today's setups → ENTRY / TARGET / STOP alerts; exits 15:31 |
| 16:15 | `.venv/bin/python bot.py screen` | scan universe on daily candles → watchlist for next trading day → Telegram digest |

Forex (global spot, alerts only, never orders):
| When (IST) | Command | What |
|---|---|---|
| ~05:45 Tue–Sat | `.venv/bin/python bot.py screen --market fx` | daily candles (close 00:00 UTC) → FX setups valid today |
| right after | `.venv/bin/python bot.py watch --market fx` | live prices → ENTRY / TARGET / STOP alerts until next 05:30 |

Schedule `watch` and `screen` with cron/launchd; `login` stays manual. `bot.py add EUR/USD --entry ... --stop ... --target ...` adds a manual FX setup.

## Dhan (default broker for strongstart / watch / order / sync)
- Env (shell profile, never this folder): `export DHAN_CLIENT_ID=... DHAN_ACCESS_TOKEN=...`
- **Python ≥ 3.10 required for data/feed/live**: dhanhq 2.2.0 uses `match`. Rebuild once:
  `rm -rf .venv && python3.11 -m venv .venv && .venv/bin/pip install dhanhq==2.2.0 kiteconnect pandas pyyaml pytest websocket-client`
  (paper `order` without credentials and the tests also run on 3.9.)
- Instruments: Dhan public scrip master CSV, parsed in memory per run (~27 MB).

| When (IST) | Command | What |
|---|---|---|
| 09:20:30 | `bot.py strongstart` | Dhan 5/15-min candles, last 20 days → strong start / skip |
| right after | `bot.py watch` | Dhan market-feed websocket LTP → ENTRY/TARGET/STOP alerts, exits 15:31 |
| after strongstart | `bot.py order --risk 1000 [--trail-r 1]` | Super Order (LIMIT entry, target, stop, trailing jump = trail-r × risk/share) per strong-start setup; qty = risk ÷ (entry − stop) |
| intraday / EOD | `bot.py sync` | Super Order book → `triggered/target/stopped/cancelled`; prints open positions |

`--broker kite` keeps the old Kite path for `strongstart` and `watch`.

**Paper vs live.** `order` logs the would-be payload to `dhan_orders.db` (table `orders`) and never calls the
order API. A real order needs **both** `export DHAN_LIVE=1` **and** `--live`. Live mode places only when LTP ≥
entry (a LIMIT buy below LTP would fill before the breakout), never re-sends a setup already ordered, and paces
orders 0.2 s apart. Plan: 20 trading days of paper before going live.

**SEBI retail-algo rules (mandatory from 1 Apr 2026):** register a static IP with Dhan (orders from other IPs
are rejected, `DH-911`), daily 2FA login / fresh access token, orders tagged with the broker's generic algo id
and kept under 10 orders/sec, and API market orders get converted to MPP limit orders — so this bot only sends
LIMIT orders.

## Driving it from Claude
- Rules: edit `config.yaml` (`when`, `entry`, `stop`, `target` expressions; names listed in the file).
- Watchlist: `bot.py list`, `bot.py add SYMBOL --entry X --stop Y --target Z [--side short]`, `bot.py rm ID`, `bot.py status ID cancelled`.
- After any rule change: `.venv/bin/python -m pytest -q` (fails if a rule uses an unknown name).

## Limits
- Long + short alerts, one entry/stop/target per setup; Dhan orders are long-only CNC; trailing only via Dhan's trailing jump; no partial exits.
- Stop/target only checked after entry triggers. Price gapping past entry fires ENTRY at the gapped price.
- NSE holidays ignored when dating setups; the watcher uses the latest batch dated ≤ today, so a holiday just rolls over.
- `universe: all` ≈ 2,000+ symbols at ~3 req/s → ~12–15 min scan.
- Watcher state is in `watchlist.db`; restart mid-day resumes from stored statuses.
