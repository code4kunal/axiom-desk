# Live manager: Dhan back-sync + stop/target management

Status: DESIGN, 2026-11-28. Nothing here is built. Owner: services/eod-bot.

## 1. What it does

You buy in the Dhan app (or the bot buys). Within minutes the position shows up in the journal.
After each close, the manager works out that position's stop, half-exit and trail using the
**same exit code the backtest uses**. It keeps one protective order at Dhan in line with that
plan. It only ever sells what you hold. It only ever raises a stop. If you change anything by
hand in Dhan, it stops managing that leg.

Out of scope: placing entries, intraday stop moves (the rules are daily-bar rules), shorts,
F&O, averaging down, and any write path from the web UI.

## 2. Decisions (with the one-line reason)

| # | Decision | Why |
|---|---|---|
| D1 | Exit logic is extracted from `backtest.simulate` into a pure step function `exits.step(state, bar) -> state, actions`; `simulate` calls it per bar. | A live rule that differs from the tested rule is an untested strategy. One function, property-tested equal to the old `simulate`. |
| D2 | Default plan for an adopted trade = `confirm_partial` exits: initial stop, sell half at +2R, stop to breakeven, then 10-session-low trail, 250-session cap. | The only exit mode with positive net R in the rerun (C: +0.41R/trade). Per-position override allowed. |
| D3 | Protection lives at Dhan as a **Forever Order (GTT)**: OCO (stop + half-target) until the half fills, then SINGLE stop. | A day order expires each evening; a CNC swing position is unprotected overnight without GTT. |
| D4 | Stops are modified **once per day after the EOD bars land** (≈ 16:30 IST), never intraday. | Rules are computed on daily closes; intraday moves would be a different, untested system. |
| D5 | Ratchet: a new stop is applied only if it is higher than the live one. Quantity sold never exceeds quantity held minus pending sells. | The two failure modes that lose real money: a lowered stop and an oversell. |
| D6 | **Paper by default**: the manager logs every intended action and sends it to Telegram; real modifications need env `DHAN_LIVE=1` AND `--live`, the same gates as `dhan_io.place`. | Matches the existing order path. Paper runs side-by-side for ≥ 20 sessions before going live. |
| D7 | A human edit wins. If a GTT price, quantity or status differs from what the manager last set, that position becomes `override` and the manager only alerts. | Never fight the person holding the phone. |
| D8 | Back-sync is polling (every 5 min, 09:10–15:40 IST, plus once at EOD), not Dhan postback webhooks. | Webhooks need a public HTTPS endpoint; polling 3 read-only endpoints every 5 min is far under any rate limit. |
| D9 | New store `live.db` (SQLite, WAL), separate from `market.duckdb`. | No fight over DuckDB's single-writer lock with the backtest and EOD jobs. |

## 3. Components

```
Dhan API ──(poll 5m)──> sync.py ──> live.db  <── manager.py (EOD) ──> Dhan GTT (paper: log only)
                                       │                ▲
                                       │        exits.step()  ◄── backtest.simulate (same code)
                                       ▼
                              journal_api /api/live ──> apps/journal  "Live" page (read-only)
```

- `exits.py` (new, pure): `Plan`, `PosState`, `step()`, `Action`. No I/O.
- `live_store.py` (new): schema, migrations, upserts.
- `live_sync.py` (new): Dhan read calls → reconciled `positions` / `fills`.
- `live_manager.py` (new): EOD run that computes desired stops and issues or logs GTT changes.
- `bot.py`: subcommands `live-sync`, `live-manage [--live]`, `adopt SYMBOL [--stop X] [--plan MODE]`, `release SYMBOL`.
- `journal_api.py`: `GET /api/live`, `GET /api/live/{symbol}` (read-only, like the rest).
- `apps/journal`: page `/live`, which shows positions, plan, current stop, next action and the action log, with the existing chart showing stop and target history as levels.

## 4. Data model (`live.db`)

```sql
create table positions(
  id integer primary key,
  symbol text not null, security_id text not null,
  source text not null,            -- bot | manual
  state text not null,             -- unmanaged | managed | override | closed
  plan text not null default 'confirm_partial',
  opened text not null,            -- first fill date (IST)
  qty integer not null,            -- current net quantity held (holdings + today's CNC)
  avg_price real not null,
  init_stop real,                  -- R anchor; null until set (unmanaged)
  stop real, target_half real, half_done integer not null default 0,
  gtt_id text, gtt_kind text,      -- OCO | SINGLE
  gtt_last_set text,               -- JSON of what WE last sent: price/trigger/qty/leg; for D7
  closed text, exit_avg real, r_realised real,
  unique(symbol, opened)
);
create table fills(          -- Dhan trade book rows, deduped on exchange trade id
  trade_id text primary key, order_id text, symbol text, side text, qty integer, price real,
  ts text, tag text           -- correlationId: 'swing<setup id>' => source=bot
);
create table actions(        -- every intended or sent change; the audit trail
  id integer primary key, ts text, position_id integer, kind text,   -- place_gtt|modify_gtt|cancel_gtt|alert
  mode text,                -- paper | live
  payload text, response text, status text   -- logged | sent | failed | skipped(reason)
);
create table snapshots(      -- raw Dhan responses, last 10 days, for debugging reconciliation
  ts text, endpoint text, body text
);
```

## 5. Back-sync (`live_sync`)

Each tick:
1. Read `get_holdings()`, `get_positions()`, `get_trade_book()`, `get_forever()`. All four are read-only and verified present in dhanhq 2.2.0 via `inspect.signature`.
2. Net quantity per symbol = delivered holdings + today's CNC net position. Use only the NSE_EQ CNC product. MIS and F&O are ignored and listed as "not managed".
3. Upsert `fills` by trade id. New buys with no open `positions` row create one. `source` is `bot` if the order tag starts with `swing`, otherwise `manual`. `avg_price` is the volume-weighted average of the buys.
4. Adoption:
   - `source=bot`: managed at once with the setup's stop.
   - `source=manual`: `unmanaged`, plus a Telegram prompt: "ADANIENT 120 @ 2,412 adopted. Stop? Reply or run `bot.py adopt ADANIENT --stop 2,330`." After 1 session with no stop it defaults to the fill-day low, capped at 8% below the average price, and sends an alert. Everything else in the plan needs an R anchor, so the stop comes first.
5. Quantity changes:
   - Quantity down with a sell fill: partial or full exit is recorded. At 0 the position is `closed`, with realised R = Σ(sell − avg)·qty / ((avg − init_stop)·qty₀).
   - Quantity down with no sell fill (for example a demat transfer): `override` and an alert.
   - Quantity up with no buy fill: probably a bonus or split. Scale the stop and average price by the factor, as `nse_eod.split_like` does; if the factor is not a known ratio, `override` and an alert.
6. GTT drift: if a live GTT differs from `gtt_last_set`, or our GTT is gone but the position is still held, set `override` and send an alert (D7).

## 6. Manager (`live_manager`, after EOD bars)

For each `managed` position:
1. Load the position's daily bars from the fill date (adjusted bars from `nse_eod.load`, the same source as the backtest). A split or bonus after the fill rescales history, so the replay runs in adjusted prices and the result is divided by the cumulative factor since the fill before it is compared with the live GTT, which is in traded prices. Without this, every split would look like a ratchet violation or a 50% stop move.
2. Replay `exits.step` from the fill bar to today. Recomputing from scratch each day is idempotent, with no hidden state to drift. The result is the desired `stop`, `half_done`, `target_half`, and whether the time cap has been hit.
3. Diff against the live GTT:
   - **First time:** place an OCO GTT. Stop leg: SELL, quantity `qty`, trigger `stop`, LIMIT `stop × (1 − 0.5%)` rounded to tick. Target leg: SELL, quantity `qty // 2`, LIMIT/trigger `target_half`.
   - **Half filled:** switch to a SINGLE GTT for the remaining quantity, with the stop at `max(stop, avg)`.
   - **Desired stop > live stop:** modify the GTT (ratchet, D5).
   - **Time cap hit:** send an alert only. No market exits from the API, because SEBI algo rules turn them into market-price-protection orders. You decide.
4. Every change goes to `actions` first and is then sent, live mode only. Send one order per call with `ORDER_SLEEP` between calls. Afterwards, read `get_forever()` back and store the result.
5. Send a daily summary to Telegram: positions, R so far, stop moves (old → new), and anything waiting on you.

**Gap risk (stated, not solved):** a gap down below the stop triggers the GTT, but the limit 0.5% under the trigger may not fill. Sync treats "trigger hit, not filled by 09:30" as an urgent alert. There is no automatic re-pricing in v1.

## 7. Safety gates (hard, tested)

- Gates are `DHAN_LIVE=1` AND `--live`; otherwise paper.
- The `~/.swing/KILL` file stops all sends at once (paper logging continues).
- Sell quantity ≤ held − pending sell quantity, checked right before every send against a fresh `get_positions()`/`get_holdings()`.
- A new stop must be > the live stop, and < last close (a stop above the close would trigger at once).
- At most 1 modification per position per day, and at most 20 sends per run. Over the limit: stop the run and alert.
- No entries, no BUY transaction type anywhere in `live_manager`. A test enumerates every order payload builder and asserts SELL.
- The token comes only from env and is never logged. `snapshots` stores response bodies with `dhanClientId` stripped.

## 8. Tests (the spec; written first)

1. **Same rules as the backtest.** For every trade in `backtest_trades.csv` of mode `confirm_partial`, replaying `exits.step` over its bars gives the same exit date, exit price and R as `simulate()`. This enumerates every trade from the file, not a hardcoded subset.
2. **Ratchet.** A sequence where the trail would go down never produces a lower live stop.
3. **Oversell.** Position 100, pending sell 50, desired OCO for 100 → refused.
4. **Human override.**
   - GTT trigger changed outside the manager → `override`, no send.
   - GTT cancelled outside the manager while the position is held → `override`, alert.
5. **Adoption.** A manual fill creates an `unmanaged` position. After 1 session the default stop is the fill-day low, capped at 8%.
6. **Bonus.** 1:1 bonus (quantity ×2, no fill) → stop and average halved, still `managed`.
7. **Paper never calls the order API.** The fake client raises on any `place_*`, `modify_*` or `cancel_*`.
8. **Live gates.** `--live` without `DHAN_LIVE=1` → paper. Kill file present → no sends.
9. **Real I/O failure path.** The client points at a closed local port. Sync records the error, leaves `positions` unchanged, and alerts. No mocked exception.

## 9. Rollout

1. **Read-only check (do first):**
   - Run `live-sync --dry` in terminal c3 against your account.
   - Confirm the response field names for holdings, positions, trade book and forever orders.
   - Pin them in `typings/dhanhq`.
2. **Build:**
   - Write tests 1–9.
   - Extract `exits.step`; `simulate` must still pass all 210 tests plus test 1.
   - Build sync and manager in paper mode.
   - Add the `/live` page.
3. **Paper period:** ≥ 20 sessions in paper mode alongside your real trades. Compare intended stops with what you did.
4. **Live:** enable live on one small position first, and keep the kill file path handy.

## 10. Unknowns that block live mode (UNVERIFIED)

- **Response field names** of `get_holdings`, `get_positions`, `get_trade_book` and `get_forever` in dhanhq 2.2.0. Only the method signatures were checked. Settled by rollout step 1.
- **GTT on T0 CNC buys:** whether Dhan accepts a CNC SELL Forever Order on the buy day, before shares settle into holdings. If not, day 0 is protected by a DAY SL-limit order, re-placed at 09:16 the next morning until settlement.
- **Selling holdings from the API:** this may require DDPI/POA. Without it, CDSL TPIN/eDIS authorisation blocks API sells. Check the account's DDPI status.
- **Static IP:** SEBI's 2025 retail-algo framework may require order API calls to come from a registered static IP. Paper mode is unaffected; live mode may need it.
- **Access-token lifetime:** if the token expires daily, sync must alert on the auth error rather than fail silently.
- **OCO quantities:** whether OCO legs accept different quantities (`quantity` vs `quantity1`), which the half exit relies on. If not, the target leg becomes a separate SINGLE GTT and the stop quantity is reduced after the half fills.
