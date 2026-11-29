# axiom-monitor

Read-only live monitor of your Dhan F&O positions and the Nifty market around them. It places no
orders and suggests none. Python computes the numbers: surface greeks, RV/IV/VRP, OI build-up,
straddle, PCR, max pain, futures basis, the Kalman trend, participant OI and guards. n8n
schedules the calls and sends Telegram messages. No LLM is involved.

Guards and the Kalman trend are **not backtested**. Each alert and trend insight is labelled that
way.

## How it runs

The monitor is one long-running local process:

- a feed thread on Dhan's live websocket (Nifty spot, near and next-month futures, your legs and
  the chain strikes near ATM) keeps last prices and builds 5-minute spot bars;
- a compute pass every few seconds writes a snapshot and appends new guard alerts, insights and
  status messages to an outbox;
- the outbox, alert book, insight holds and the straddle reference are saved to a state file
  (`~/.axiom-monitor/state.json` by default) after every pass.

`GET /tick?after=<seq>` returns outbox items above the cursor and drops the ones at or below it.
n8n sends back the last `seq` it delivered, so a failed Telegram send is retried and a restart
re-sends only what was never delivered. A plain `/tick` without `after` only reads.
`/tick` answers 503 when the compute loop has stopped or its last pass is older than
`loop_stale_s`, which n8n reports as MONITOR DOWN. `GET /state` is a pure read: the snapshot plus
the last 4 sessions of 5-minute bars, the daily bars and both Kalman lines. It answers 200 even
when the loop is dead, so a screen can still show the last state; check `loop.ok` (with
`loop.alive`, `loop.pass_age_s` and `loop.error`) before treating the numbers as current.

## 1. Config

```bash
cp services/monitor/monitor.example.json services/monitor/monitor.json
```

Edit the limits in that file. `monitor.json` is gitignored.

`insights` optionally overrides an insight rule's band (`hi_enter`, `hi_exit`, `lo_enter`,
`lo_exit`) and `hold_minutes`, keyed by rule id (for example `pcr_oi`). Rules you leave out keep
their defaults. An unknown rule id or field stops the monitor at start with a message naming it.

The futures ids come from Dhan's compact scrip master. Download it each morning to the
`scrip_master` path (URL UNVERIFIED, check it on dhanhq.co/docs):

```bash
mkdir -p ~/.axiom-monitor
curl -s -o ~/.axiom-monitor/api-scrip-master.csv https://images.dhan.co/api-data/api-scrip-master.csv
```

Without it, basis and build-up stay empty and every pass says the futures are missing.

## 2. Prerequisite: Dhan Data API

The option chain, history and live feed need an active Dhan Data API subscription (₹499 per
30 days). When it lapses the feed closes with code 806: you get one "subscription lapsed"
message and the numbers and guards stay off until you renew it and restart the monitor.

## 3. Secrets (set them yourself, in your own shell)

Generate the access token on web.dhan.co. It lasts 24 h from when you make it. Write it to a
file that only you can read and point `DHAN_TOKEN_FILE` at it; the monitor re-reads the file
when it changes, so a new token takes effect without a restart:

```bash
export DHAN_CLIENT_ID=...
export DHAN_TOKEN_FILE=~/.axiom-monitor/dhan-token   # write the token here, chmod 600
export MONITOR_KEY="$(openssl rand -hex 16)"; echo "$MONITOR_KEY"
```

`MONITOR_KEY` is required: the monitor refuses to start without it, and every endpoint, `/health`
included, answers 401 to a request without the right `X-Monitor-Key`. A keyless `/tick?after=<n>`
would let any web page you open drop your pending alerts.

`DHAN_ACCESS_TOKEN` still works when no token file is set, but it cannot refresh without a
restart. No secret is logged, printed, saved to the state file or returned by `/tick` or
`/state`.

The data APIs need no static IP, so the monitor runs on the laptop.

## 4. Run the monitor

```bash
caffeinate -i uv run axiom-monitor
```

`caffeinate -i` keeps the Mac from idle-sleeping while the monitor runs. Closing the lid still
sleeps the laptop and stops everything: on wake you get one "asleep from ... to ..." message and
the missed 5-minute bars are refilled from Dhan history.

It binds 127.0.0.1:8787 only. Smoke test (reads, acknowledges nothing):

```bash
curl -s -H "X-Monitor-Key: $MONITOR_KEY" http://127.0.0.1:8787/tick | python3 -m json.tool
curl -s -H "X-Monitor-Key: $MONITOR_KEY" http://127.0.0.1:8787/state | python3 -m json.tool | head -80
```

Check `unmatched_legs` in the output. Those legs carry no guard, because the Dhan trading-symbol
format for futures is UNVERIFIED. `errors` names anything that failed this pass.

## 5. n8n

```bash
npx n8n
```

Open http://localhost:5678. Run n8n on the host, not in Docker, so `127.0.0.1:8787` resolves.
If you use Docker, change both HTTP nodes to `http://host.docker.internal:8787` (UNVERIFIED on a
127.0.0.1-bound service).

1. Import `services/monitor/n8n-workflow.json`.
2. Create credential **Header Auth** named `Axiom monitor key`: name `X-Monitor-Key`, value
   `$MONITOR_KEY`. Attach it to both HTTP nodes.
3. Create credential **Telegram** named `Telegram bot` with your BotFather token. Attach it to
   both Telegram nodes.
4. Replace `SET_YOUR_CHAT_ID` in both Telegram nodes (ask @userinfobot for your id).
5. Activate the workflow. The cursor and de-duplication use workflow static data, which persists
   only in active runs, not manual test runs.

Each run sends one Telegram message (the `Join` node), kept under Telegram's 4096-character
limit; what does not fit goes on the next call. The cursor and the de-duplication state (errors,
unmatched legs, MONITOR DOWN and back up) move only in the `Ack` node, after that message was
sent. A failed send changes nothing and is retried whole on the next call; a sent one is never
repeated.

## What you get on Telegram

| When | Message |
| --- | --- |
| Guard opens, worsens 1.5×, clears | `NOT BACKTESTED GUARD: ...`, `WORSE: ...`, `Cleared: ...` |
| An insight rule fires on a closed bar | One sentence naming the number it rests on |
| Feed stale 30 s in session, token expired, subscription lapsed, final feed code | One message naming which, and that numbers and guards are off until it clears |
| Laptop wakes from sleep | `Laptop asleep from ... to ...` |
| Participant OI published (19:00–22:00 IST) | Day-on-day net change for Client, DII, FII, Pro with its as-of date; one late notice if it is not out by 22:00 |
| `/tick` unreachable or the compute loop stopped | `MONITOR DOWN, guards are NOT running` once, then `Monitor back up` |
| Token expired or a call fails | `MONITOR ERROR ...` once per distinct error |
| A leg can't be matched | `NOT GUARDED, legs the monitor could not match: ...` once per change |
| 15:35 IST, Mon–Fri | Summary read from `/state` (it never drains the outbox); headed `STALE, MONITOR DOWN` with the last-pass time when the loop is not running |

n8n calls `/tick` every minute 09:15–15:35 IST (the 15:30 pass closes the day's bars) and every 10 minutes 19:00–22:30 IST, Mon–Fri.
The monitor knows NSE holidays: on a holiday it builds no bars, sends no insights and does not
look for a participant file.
