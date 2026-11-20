# axiom-monitor

Read-only live monitor of your Dhan F&O positions. It places no orders. Python computes the
numbers: surface greeks, RV/IV/VRP, OI build-up and guards. n8n schedules the runs and sends
Telegram messages. No LLM is involved.

Guards are **not backtested**. Each alert is labelled that way.

## 1. Config

```bash
cp services/monitor/monitor.example.json services/monitor/monitor.json
```

Edit the limits in that file. `monitor.json` is gitignored.

## 2. Secrets (set them yourself, in your own shell)

Generate the access token on web.dhan.co. It lasts 24 h, so redo this each morning.

```bash
export DHAN_CLIENT_ID=...
export DHAN_ACCESS_TOKEN=...
export MONITOR_KEY="$(openssl rand -hex 16)"; echo "$MONITOR_KEY"
```

The data APIs need no static IP, so the monitor runs on the laptop.

## 3. Run the monitor

```bash
uv run axiom-monitor
```

It binds 127.0.0.1:8787 only. Smoke test:

```bash
curl -s -H "X-Monitor-Key: $MONITOR_KEY" http://127.0.0.1:8787/tick | python3 -m json.tool
```

Check `unmatched_legs` in the output. Those legs carry no guard, because the Dhan trading-symbol
format for futures is UNVERIFIED. `errors` names any underlying that failed.

## 4. n8n

```bash
npx n8n
```

Open http://localhost:5678. Run n8n on the host, not in Docker, so `127.0.0.1:8787` resolves.
If you use Docker, change both HTTP nodes to `http://host.docker.internal:8787/tick` (UNVERIFIED
on a 127.0.0.1-bound service).

1. Import `services/monitor/n8n-workflow.json`.
2. Create credential **Header Auth** named `Axiom monitor key`: name `X-Monitor-Key`, value
   `$MONITOR_KEY`. Attach it to both HTTP nodes.
3. Create credential **Telegram** named `Telegram bot` with your BotFather token. Attach it to
   both Telegram nodes.
4. Replace `SET_YOUR_CHAT_ID` in both Telegram nodes (ask @userinfobot for your id).
5. Activate the workflow. De-duplication uses workflow static data, which persists only in active
   runs, not manual test runs.

## What you get on Telegram

| When | Message |
| --- | --- |
| Guard opens, worsens 1.5×, clears | `NOT BACKTESTED GUARD: ...`, `WORSE: ...`, `Cleared: ...` |
| `/tick` unreachable | `MONITOR DOWN, guards are NOT running` once, then `Monitor back up` |
| Token expired or an underlying fails | `MONITOR ERROR ...` once per distinct error |
| A leg can't be matched | `NOT GUARDED, legs the monitor could not match: ...` once per change |
| 15:35 IST, Mon–Fri | P&L, greeks per underlying, ATM IV / RV20 / VRP, open guards |

The minute schedule runs Mon–Fri 09:15–15:30 IST. NSE holidays are not filtered; on a holiday,
expect stale-data ticks, not silence.
