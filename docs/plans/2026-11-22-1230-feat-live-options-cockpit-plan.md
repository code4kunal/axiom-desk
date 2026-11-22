---
title: Live Nifty Options Cockpit - Plan
type: feat
date: 2026-11-22
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Live Nifty Options Cockpit - Plan

## Goal Capsule

- **Objective:** During market hours the trader sees, for their own Nifty book, the spot trend, what options and futures are pricing, and a plain sentence on what changed. They see it on Telegram and on a local desk screen. Each number either traces to a computed value or says it is stale, a proxy, or not backtested.
- **Means:** extend the existing read-only monitor (`services/monitor`, commit `c04888a`) into a long-running local process with a Dhan websocket feed. It publishes a read-only snapshot to a local-only desk screen drawn on a first slice of the shared chart engine (KTD1, KTD3, KTD11).
- **Authority:** this plan's Requirements win on behaviour. Its KTDs win on mechanism. The options wizard plan (`docs/plans/2026-11-18-1211-feat-options-wizard-plan.md`) and the charts plan (`docs/plans/2026-11-13-2300-feat-axiom-charts-plan.md`) still govern everything this plan does not amend. The project and global `CLAUDE.md` rules override all three.
- **Stop conditions:** stop and ask if Dhan's live feed refuses the account for a reason other than the token (codes 805, 806 or 808). Also stop and ask if a real feed frame contradicts the documented byte layout in a way the parser cannot absorb. Stop as well if PR #21 (chart colour tokens) is rejected rather than merged.
- **Execution profile:** two PRs. PR1 is the backend, usable through Telegram on its own. PR2 is the chart engine slice and the desk screen. Feature pipeline per `CLAUDE.md`: archify diagram before U1, ui-ux-pro-max then impeccable before and after the PR2 screen work.
- **Who finishes:** the implementing agent builds and verifies, and the trader runs it live and approves each merge. Before any merge, `ponytail:ponytail-review` runs on the full diff.

---

## Product Contract

### Summary

The plan turns the minute-polled monitor into a continuous local service. It adds the Kalman trend on Nifty daily and 5-minute bars, straddle, PCR, max pain, futures basis and build-up, end-of-day participant positioning, and rule-written insights. All of it goes out through the existing n8n and Telegram path and through a new desk screen that runs only on the trader's laptop.

### Problem Frame

The trader runs Nifty options for themselves. Today they put together the trend from a TradingView indicator, premiums and OI from the broker app, and FII/DII positioning from NSE's evening file. Then they work out by hand what they mean together for their positions. The monitor committed in `c04888a` already prices their book off a fitted surface and guards it. But it wakes only when n8n calls it once a minute, sees no futures, holds no bar history and has no screen. A trend crossover or a straddle collapsing mid-session reaches them only if they happen to be watching three tools at once.

### Requirements

**Trend**

- R251. The Kalman trend (fast length 50, slow length 150; trend up while fast > slow) is computed for Nifty spot on completed daily sessions and on completed 5-minute bars.
- R252. A Kalman value is shown only after its warm-up. A series with too little history says "warming up", never a number.
- R253. Every Kalman crossover and every insight built on it carries the label "not backtested". It keeps that label until the options gate in the options wizard plan (R242) passes on it.

**Options and futures numbers**

- R254. Each update carries the ATM straddle premium at the current ATM strike and, separately, the decay of the straddle at the strike locked at the session's reference time.
- R255. Each update carries PCR by OI and by volume, and max pain, for the nearest expiry, plus the expiry they refer to.
- R256. Each update carries near-month futures basis to spot in points and annualised percent, and futures OI build-up (long or short build-up, unwinding, covering).
- R257. The existing book greeks, ATM IV, RV20, VRP, OI moves near spot and the user's strikes, and guards keep working and stay labelled as today.
- R258. Market numbers (R251, R254–R256) keep updating when the positions call fails. A positions failure blanks only book numbers and guards, and says so.

**Positioning**

- R259. End-of-day participant OI (Client, DII, FII, Pro) is fetched once per trading day after NSE publishes it. It is shown with its "as of" date, and the day-on-day change in each participant's net index futures and index options is reported.
- R260. Intraday OI and basis moves are labelled as proxies and never as FII, DII or institutional flow.

**Insights and delivery**

- R261. Insights are fixed rules over computed numbers. Each sentence names the number it rests on, and no language model writes or edits them.
- R262. An insight fires on a closed bar only, does not repeat while its condition holds, and does not flip back and forth when a number sits on its threshold.
- R263. Guard alerts and insights reach Telegram through the existing n8n workflow exactly once each, including across a monitor restart.
- R264. Telegram gets one message when the feed goes stale, the laptop wakes from sleep, the Dhan token expires, or the Dhan Data API subscription lapses. Each message names which one happened and that numbers and guards are off until it clears.

**Desk screen**

- R265. A desk screen shows Nifty spot candles with both Kalman lines and crossover markers on daily and 5-minute timeframes, plus a rail with straddle, PCR, max pain, basis, build-up, participant OI, VRP, greeks, guards and the latest insights.
- R266. The screen runs only on the trader's laptop against the local monitor and returns "not found" in any deployed build.
- R267. The screen shows a distinct state for warming up, stale feed, monitor down, token expired, subscription lapsed and market closed.

**Boundaries carried from the existing system**

- R268. Nothing in this plan places, modifies or suggests an order, and nothing is published or sent anywhere except the trader's own Telegram chat.
- R269. Secrets (Dhan client id, access token, monitor key) come only from the trader's environment or a token file they write. No code logs, prints, returns or commits them.

### Key Decisions

- **Personal and read-only.** No orders, nothing published. Governs R268. (session-settled: user-approved — chosen over an agent that can place orders: live testing starts with what the trader can use without risk)
- **Telegram through n8n; Python owns every number.** Governs R261, R263. (session-settled: user-approved — chosen over Hermes: n8n only schedules and formats, so the maths stays testable)
- **The plan includes the chart screen.** Governs R265–R267. (session-settled: user-directed — chosen over a data-first plan with no screen)
- **Scope as confirmed:**
  - local-only screen;
  - Kalman on daily and 5-minute bars, not 1-minute;
  - "institutional" means only the EOD participant file;
  - rule-based insights;
  - Nifty only.

  Governs R251, R259–R261, R266. (session-settled: user-approved — chosen over a deployed screen, 1-minute Kalman and LLM-written insights: positions stay off the public deploy, the 1-minute warm-up would take most of the session, and every sentence must trace to a number)

### Success Criteria

- On a normal trading day the trader can follow their book from Telegram and the local screen without opening TradingView, the broker app's chain or NSE's participant file.
- A laptop sleep, token expiry or feed drop always produces a Telegram message within one minute of the monitor noticing, never silence.

### Scope Boundaries

- Underlyings other than Nifty. Config allows them, but they are not tested here. Non-Nifty legs keep appearing in `unmatched_legs`.
- Backtesting the Kalman rule or any insight. That belongs to the options wizard lab (wizard U16–U18).
- The Pine indicator's drawing extras: ATR level boxes, labels and retest marks.
- Participant trading-volume file (`fao_participant_vol`).
- Special sessions (Muhurat, budget Saturday). They fall outside n8n's Mon–Fri schedule and are documented as unsupported.
- Considered and not built:
  - **Market-wide halt detection.** A 45-minute halt reads as a stale feed, and the message says no ticks either way. Revisit if a halt is ever misread.
  - **Live pricing of non-Nifty legs.** The unmatched-legs list already shows them. Revisit if the trader holds non-Nifty positions often.
  - **Running on a VPS.** The laptop is enough for a personal monitor. Revisit when the platform cockpit (wizard KTD6) is built.

#### Deferred to Follow-Up Work

- Cross-check the Kalman golden against TradingView values the trader exports. The fixed-start golden in U1 does not wait on it.
- The platform cockpit through `services/api` behind sign-in (wizard KTD6, U12–U13). This plan's local screen does not replace it.
- The rest of the chart engine (charts plan U9 beyond the slice in U10).

### Outstanding Questions

- Q1 (merge gate for PR2, not blocking build). PR #21 must merge before U9's token amendment can land on `main`.
- Q2 (deferred). The NSE 2027 holiday list is published in December. U5 ships 2026 and fails loudly on a 2027 date until the trader adds the list.
- Q3 (proposed fix from review, needs the trader's approval). n8n runs on the same laptop, so during lid-close sleep nothing can send a message, and `caffeinate -i` does not prevent lid-close sleep. The second success criterion should read: "always produces a Telegram message within one minute of the monitor noticing it on wake, never a silent resume."

---

## Planning Contract

### Key Technical Decisions

- KTD1. **The monitor becomes a long-running process with one compute loop.** A feed thread keeps last prices and builds 5-minute bars. A compute pass runs every few seconds and writes a snapshot plus an outbox of new alerts and insights. `GET /tick?after=<seq>` returns outbox items with a sequence number above the cursor n8n sends back. Items are dropped and the state file saved only once a later call acknowledges them, so a failed Telegram send or a restart neither loses nor repeats a message (R263). `/tick` also reports the age of the last compute pass and whether the loop thread is alive, and it returns an error when the pass is stale, so a dead loop reaches n8n's existing MONITOR DOWN path (R264). `GET /state` is a pure read of the snapshot. Rationale: a websocket feed and bar history cannot depend on n8n's minute calls, and today `/tick` changes alert state, so a second caller would take Telegram's messages. This amends the minute-poll design in `services/monitor/README.md`.
- KTD2. **Token from a file, re-read on failure; alert and insight state saved to disk.** The monitor re-reads `DHAN_TOKEN_FILE` when it gets a 401 or websocket code 807, and only after the file changes. Outbox, alert book, insight holds and the straddle reference are saved to a JSON state file after each pass. Rationale: tokens last 24 h from when they are made, so they die mid-session. A restart that forgot its alert state would re-send every open alert. Client id and monitor key come from the environment. `DHAN_ACCESS_TOKEN` stays accepted as a fallback when no token file is set, but it cannot be refreshed without a restart.
- KTD3. **The desk reads `/state` through a server route, and both the route and the page exist only when enabled.** The route `apps/desk/src/app/api/cockpit/state/route.ts` and the page `apps/desk/src/app/cockpit/page.tsx` both return 404 unless `COCKPIT_MONITOR_URL` is set; the page calls `notFound()`. The cockpit runs on a dev server bound to 127.0.0.1, and the route rejects any Host other than `localhost` or `127.0.0.1`. That keeps the book off the Wi-Fi and stops a visited page from reaching it through DNS rebinding. It adds `X-Monitor-Key` on the server side, so the browser never sees the key and the monitor needs no CORS. Rationale: the desk deploys to Vercel, so without this gate a deploy would publish the screen. It skips the capability registry, which is the platform's path (wizard KTD6). Pattern: `apps/desk/src/app/api/capabilities/[name]/route.ts`.
- KTD4. **The Kalman filter is written from textbook Kalman maths under the neutral name `kalman_trend`, in `axiom_chartmath`.** Rationale: Kalman Trend Levels [BigBeluga] is CC BY-NC-SA 4.0, which does not fit a shared package of a commercial platform. The filter itself is generic: gain `P/(P+R)` with `R = 0.01·length` and `Q = 0.1/length`. Registering it in `packages/chartmath/src/axiom_chartmath/indicators/registry.py` picks up the warm-up and golden tests that loop over every indicator. It also matches wizard KTD11.
- KTD5. **Warm-up is declared as 2×length bars.** That is 300 daily sessions and 300 five-minute bars, i.e. 4 sessions. Rationale: the start value still weighs about 4% after 150 bars of the slow line and about 0.2% after 300. The research callers' 150-bar cut leaves the value dependent on the start date.
- KTD6. **The straddle decay strike locks at the first non-low-quality ATM mid at or after 09:20.** A late start fills the reference from intraday history. A late-start reference comes from trade candles, not bid/ask mids, and is labelled "trade-based reference". The current-ATM straddle is reported separately. Rationale: a strike that follows spot counts price moves as decay. Mids at 09:15 are wide and already flagged by `low_quality_spread`.
- KTD7. **Futures come from Dhan's scrip master, not from symbols.** The near-month NIFTY future's security id and its holiday-shifted expiry are read from the compact scrip master, refreshed daily. In expiry week, build-up uses near plus next-month OI combined and says "combined". Rationale: Dhan's symbols cannot tell weekly options apart and its documented futures format is out of date. Rollover would read as unwinding.
- KTD8. **Websocket close codes 805, 806 and 808 are final; 807 and 809 wait for a new token file; network drops back off from 1 s to 60 s.** Rationale: Dhan says repeated 805s may get the account blocked. Each final code sends one Telegram message naming the code, through the same status-message path as R264. 806 is reported as "subscription lapsed" and 807/809 as "token expired".
- KTD9. **Insights use enter/exit bands, run on closed bars only, and hold for at least 15 minutes before a reverse insight.** The band and hold values live in `monitor.json`. Rationale: PCR near 1.0, basis near 0 and Kalman lines a few points apart would otherwise flap. The existing `AlertBook` handles escalation only.
- KTD10. **NSE holidays are a checked-in, sourced list in `axiom_data`.** Rationale: empty sessions would produce false "decay 0%" insights. A holiday 404 for the participant file must be told apart from a late or changed file. Market status from the feed is a cross-check, not the source.
- KTD11. **The chart slice is the start of the real engine in `packages/chart-ts`.** It covers candles, line series, point markers, horizontal level lines and the crosshair, grown from `tools/benchmarks/renderer/src/custom.ts`. (session-settled: user-directed — chosen over waiting for the charts plan or drawing a throwaway chart inside the page: nothing built here is thrown away later)
- KTD12. **Websocket client library pinned to a release at least two weeks old.** No websocket client is in `uv.lock`, and the stdlib has none. The exact package and version are chosen at implementation and recorded with their release date (UNVERIFIED until then).

### High-Level Technical Design

Components and data flow:

```mermaid
flowchart TB
  subgraph Dhan
    WS[Live feed websocket]
    REST[REST: positions, option chain, intraday, historical, scrip master]
  end
  NSE[NSE archive: participant OI CSV]
  subgraph Monitor["services/monitor (laptop, 127.0.0.1:8787)"]
    FEED[Feed thread: prices, OI, 5-min bars]
    LOOP[Compute pass every few s]
    SNAP[(Snapshot)]
    OUT[(Outbox: alerts + insights)]
    STATE[(State JSON on disk)]
  end
  WS --> FEED --> LOOP
  REST --> LOOP
  NSE --> LOOP
  LOOP --> SNAP
  LOOP --> OUT
  LOOP <--> STATE
  N8N[n8n] -- GET /tick after cursor --> OUT
  N8N --> TG[Telegram]
  ROUTE[apps/desk server route, enabled only locally] -- GET /state --> SNAP
  ROUTE --> SCREEN[Cockpit screen: chart-ts + rail]
```

Feed connection states (KTD8):

```mermaid
stateDiagram-v2
  [*] --> Connecting
  Connecting --> Live: first data packet
  Connecting --> Backoff: network error
  Live --> Stale: no packet for 30 s in session
  Stale --> Live: packet arrives
  Live --> Backoff: socket closed by network
  Backoff --> Connecting: 1 s .. 60 s
  Live --> WaitToken: code 807 or 809
  WaitToken --> Connecting: token file changed
  Live --> Halted: code 805, 806 or 808
  Halted --> [*]: operator restarts
```

One compute pass:

```mermaid
sequenceDiagram
  participant L as Compute pass
  participant F as Feed state
  participant D as Dhan REST
  participant M as Maths (chartmath, options)
  participant S as Snapshot / Outbox / State file
  L->>F: last prices, closed 5-min bars, feed status
  L->>D: option chain (throttled), positions
  Note over L,D: positions failure blanks only book and guards (R258)
  L->>M: Kalman, straddle, PCR, max pain, basis, build-up, greeks, VRP
  M-->>L: numbers + breaches + insight candidates
  L->>S: snapshot; new alerts and insights to outbox; save state
```

### Assumptions

- The trader's Dhan Data API subscription (₹499 per 30 days) is active. The monitor's option chain calls already need it.
- The documented feed byte layout holds. U3 captures one real frame before the parser is final.

### System-Wide Impact

- **`/tick` contract changes meaning.** It returns outbox items after a cursor instead of running a pass (KTD1). A manual curl without n8n's cursor only reads; it acknowledges nothing unless it sends a later cursor. U8 moves the 15:35 summary to `/state`, and the README says so.
- **Desk deploy.** The new route and page ship in every desk build. KTD3's env gate is the only thing keeping them dark on Vercel, so U11 tests the 404.
- **Shared packages.** `kalman_trend` joins the chartmath registry, so the registry-wide tests now cover it. `packages/chart-ts` becomes the base the charts plan's U9 extends.
- **Dhan account.** The feed uses one of the account's five connections, and a sixth kicks the oldest (KTD8).

### Risks and Dependencies

| Risk | Mitigation |
|---|---|
| Feed byte layout differs from the docs | U3 captures one real frame before the parser is final; stop condition in the Goal Capsule |
| Repeated 805 disconnects get the account blocked | KTD8 makes 805 final, with one message and no retry |
| Token dies mid-session | KTD2 token file plus R264 message |
| PR #21 tokens change before merge | U9 waits on the merge; Q1 |
| NSE blocks the participant file fetch | Browser User-Agent; a late file is reported, not silent (U6) |
| Kalman insights read as signals | R253 label enforced by a test over every rule (U7) |
| Holiday list missing for 2027 | U5 raises; Q2 |

### Sequencing

U1 to U7 have no UI and form PR1. U8 integrates them. PR2 (U9 to U11) builds against PR1's `/state` contract.

---

## Implementation Units

### PR1: Live monitor backend

Waits on: nothing.

### U1. Kalman trend indicator in chartmath

- **Goal:** a registered `kalman_trend` indicator with fast and slow lines and a trend-up flag.
- **Requirements:** R251, R252 (KTD4, KTD5).
- **Dependencies:** none.
- **Files:**
  - `packages/chartmath/src/axiom_chartmath/indicators/trend.py` (or a new `kalman.py` beside it)
  - `packages/chartmath/src/axiom_chartmath/indicators/registry.py`
  - `specs/quant/kalman_trend.md`
  - `specs/quant/golden/indicators/kalman_trend.json` and its generator
  - `packages/chartmath/tests/test_kalman_trend.py`
- **Approach:**
  1. Write the filter from the textbook recursion. Bar 0 seeds from the previous close, as the research port does.
  2. Register it with a declared 2×length warm-up and the multi-output stepper shape that `supertrend` uses.
  3. Generate the golden from a fixed-start synthetic series plus one real Nifty daily series, with the start date recorded in the spec.
- **Patterns to follow:** `supertrend` in `indicators/trend.py`; research port `research/swing-screeners/swing.py` (`kalman`, branch `claude/upbeat-hermann-e35a41`) and its `test_kalman_matches_pine`.
- **Test scenarios:**
  - The first two values match the hand-derived recursion.
  - The steady-state gain matches 0.0613 for length 50 and 0.0209 for length 150, to 4 dp.
  - On a rising then falling ramp, the trend flag goes up then down exactly once each.
  - No value is emitted before the declared warm-up (the existing registry-wide test).
  - The incremental update equals a full recompute on the last bar.
  - Matches the golden file.
- **Verification:** the registry-wide tests and the golden pass, and mutating the gain or the seed fails a test.

### U2. Dhan REST additions and token file

- **Goal:** the client can fetch intraday bars, dated daily OHLC and the scrip-master rows it needs, and re-reads its token from a file.
- **Requirements:** R251, R256, R269 (KTD2, KTD7).
- **Dependencies:** none.
- **Files:**
  - `packages/data/src/axiom_data/vendors/dhan.py`
  - `packages/data/src/axiom_data/vendors/dhan_master.py`
  - `packages/data/tests/test_dhan.py`
  - `packages/data/tests/test_dhan_master.py`
  - `packages/data/tests/fixtures/scrip_master_sample.csv`
- **Approach:**
  1. Add `/charts/intraday` (5-minute) and dated `/charts/historical`, keeping the injectable transport.
  2. Add a scrip-master parser that keeps only NSE index futures and options for configured underlyings, keyed by security id with expiry, strike, option type and lot.
  3. The token provider reads `DHAN_TOKEN_FILE` and re-reads it only when the file changes.
- **Patterns to follow:** `DhanClient` and the `Recorder` transport in `test_dhan.py`; `test_error_never_carries_the_token`.
- **Test scenarios:**
  - An intraday response becomes bars with IST timestamps.
  - A 90-day limit splits a longer request into calls.
  - Scrip-master rows for the 01-Dec and 22-Dec weeklies with the same trading symbol stay two contracts.
  - The near-month future and the next month resolve from the master on a date before and on expiry day.
  - A 401 with an unchanged token file raises without a retry storm.
  - A 401 after the file changed retries once with the new token.
  - No error message or repr contains the token.
- **Verification:** tests pass with recorded responses, and mutating the expiry pick or the file-change check fails a test.

### U3. Dhan live feed client

- **Goal:** a websocket client that subscribes by security id and turns frames into price, OI and status events.
- **Requirements:** R251, R256, R264 (KTD8, KTD12).
- **Dependencies:** U2.
- **Files:**
  - `packages/data/src/axiom_data/vendors/dhan_feed.py`
  - `packages/data/tests/test_dhan_feed.py`
  - `packages/data/tests/fixtures/dhan_feed_frames.bin` (hand-built, then one captured real frame with ids scrubbed)
  - root `pyproject.toml`
  - `uv.lock`
- **Approach:**
  1. Parse the little-endian Full, Quote, OI, Index, Prev Close and Disconnect packets, looping over several packets per frame by the header length.
  2. Answer pings.
  3. Apply KTD8 on close.
  4. Never log the connect URL, because it carries the token. Wrap every library error in a feed error that carries only the close code or status, never the library's message.
- **Execution note:** capture one real frame with the trader's session before finalising the offsets, since Dhan's docs mix 0- and 1-based numbering.
- **Test scenarios:**
  - A Full packet decodes LTP, OI, volume and LTT to known values.
  - A frame with three packets back to back yields three events.
  - A code-50 packet with 807 moves the client to waiting for a token and opens no new connection until the file changes.
  - A code-50 packet with 805 halts the client and emits one halt event.
  - A real local websocket server that drops the connection causes reconnects with growing backoff, capped at 60 s.
  - A connect to a closed local port goes to backoff, not a crash.
  - Errors raised through a real socket (refused port, server closing mid-frame) never contain the token in their text or repr.
- **Verification:** the I/O failure tests run through a real socket and fail against a version with the backoff removed.

### U4. Market metrics

- **Goal:** pure functions for straddle (current ATM and locked-strike decay), PCR, max pain, basis and futures build-up.
- **Requirements:** R254–R256, R260 (KTD6, KTD7).
- **Dependencies:** none.
- **Files:**
  - `packages/options/src/axiom_options/metrics.py`
  - `packages/options/tests/test_metrics.py`
- **Approach:**
  1. Read from the existing `Chain` and `Side` types.
  2. Build-up reuses `axiom_options.positioning.classify`.
  3. Basis is futures minus spot, in points and annualised over days to futures expiry.
  4. Every output carries its expiry and an `oi_as_of` time.
- **Patterns to follow:** `axiom_options/positioning.py`, `vol.py`.
- **Test scenarios:**
  - Max pain on a hand-built chain equals the strike found by brute-force payout sums.
  - PCR by OI and by volume on a known chain.
  - A strike missing one side is skipped and listed.
  - The locked-strike decay is unchanged by a spot move with no premium change.
  - The current-ATM straddle follows spot.
  - The ATM pick on an exact tie between two strikes is deterministic.
  - Basis annualisation on the futures expiry day does not divide by zero.
  - Expiry-week build-up uses combined near and next OI and labels it.
- **Verification:** tests pass, and mutating the payout sum or the combined-OI switch fails a test.

### U5. NSE trading calendar

- **Goal:** know which days and times are trading sessions.
- **Requirements:** R258, R259, R262 (KTD10).
- **Dependencies:** none.
- **Files:**
  - `packages/data/src/axiom_data/nse_calendar.py`
  - `packages/data/tests/test_nse_calendar.py`
- **Approach:**
  1. Enter NSE's 2026 holiday list with its circular reference.
  2. Feed it to the existing `SessionCalendar` in `packages/chartmath/src/axiom_chartmath/bars.py`, which already holds the 09:15–15:30 session and the weekday check. Add only a previous-trading-day helper.
  3. Raise on a year with no list (Q2).
- **Patterns to follow:** `SessionCalendar` in `packages/chartmath/src/axiom_chartmath/bars.py`; dated rules in `packages/data/src/axiom_data/fno_rules.py`.
- **Test scenarios:**
  - A listed holiday and a weekend are not trading days.
  - The previous trading day skips a holiday.
  - The last bar of the session is 15:25–15:30.
  - A 2027 date raises with a message naming the missing list.
- **Verification:** tests pass, and mutating a boundary fails a test.

### U6. Participant OI end-of-day

- **Goal:** parse and fetch NSE's participant OI file and report day-on-day net changes.
- **Requirements:** R259, R260.
- **Dependencies:** U5.
- **Files:**
  - `packages/data/src/axiom_data/vendors/nse_participant.py`
  - `packages/data/tests/test_nse_participant.py`
  - `packages/data/tests/fixtures/fao_participant_oi_sample.csv`
- **Approach:**
  1. Build the URL `nsearchives.nseindia.com/content/nsccl/fao_participant_oi_DDMMYYYY.csv`.
  2. Fetch with a browser User-Agent.
  3. Skip the title row, strip header names, and assert the four participants plus TOTAL.
  4. Use the calendar to tell a holiday from a missing file.
  5. The fetch schedule lives in U8.
- **Patterns to follow:** `axiom_data/vendors/bhavcopy.py` (`url_for`, `parse_csv`, fixtures, a later check against a real file).
- **Test scenarios:**
  - The sample parses to four participants whose long sums equal TOTAL.
  - Header names with trailing spaces parse.
  - A missing participant row raises.
  - A 404 on a holiday is reported as no file expected.
  - A 404 on a trading day is reported as late.
  - The net index futures change between two days is computed per participant.
- **Verification:** tests pass on the fixture, and one real file parses (download needs the trader's OK).

### U7. Insight rules

- **Goal:** a rule table that turns numbers into short, labelled sentences, with bands and holds.
- **Requirements:** R253, R260–R262 (KTD9).
- **Dependencies:** U1, U4, U6.
- **Files:**
  - `packages/options/src/axiom_options/insights.py`
  - `packages/options/tests/test_insights.py`
- **Approach:**
  1. Each rule has an id, the inputs it reads, an enter band, an exit band, a minimum hold and a sentence template that prints the number.
  2. The first set covers:
     - Kalman crossover, daily and 5-minute;
     - straddle decay past a band;
     - PCR crossing its band;
     - max pain shift;
     - basis turning negative;
     - a build-up change;
     - a participant net-futures swing;
     - VRP sign change.
  3. Labels come from R253 and R260.
  4. The state of holds is serialisable for KTD2.
- **Patterns to follow:** `axiom_options/guards.py` `AlertBook` (transitions only, scope-checked clearing).
- **Test scenarios:**
  - A number that wobbles across a single threshold inside the band fires once.
  - A reverse insight within the hold time is held back, then fires after it.
  - Every rule that reads a Kalman value produces text containing "not backtested". The test enumerates every rule in the table.
  - No intraday insight contains "FII", "DII" or "institutional". The test enumerates every rule in the table.
  - Every sentence contains the number it rests on. The test enumerates every rule.
  - The state round-trips through JSON and gives the same next result.
- **Verification:** tests pass, and removing the exit band or the hold fails a test.

### U8. Monitor runtime: feed, loop, snapshot, outbox, persistence

- **Goal:** the monitor runs continuously and serves `/tick` (drain) and `/state` (read).
- **Requirements:** R251–R264, R268, R269 (KTD1, KTD2, KTD5, KTD6, KTD8, KTD10).
- **Dependencies:** U1–U7.
- **Files:**
  - `services/monitor/src/axiom_monitor/tick.py` (split into compute and runtime as needed)
  - `services/monitor/src/axiom_monitor/runtime.py`
  - `services/monitor/src/axiom_monitor/server.py`
  - `services/monitor/src/axiom_monitor/config.py`
  - `services/monitor/monitor.example.json`
  - `services/monitor/n8n-workflow.json`
  - `services/monitor/README.md`
  - `services/monitor/tests/test_monitor.py`
  - `services/monitor/tests/test_runtime.py`
- **Approach:**
  1. Subscribe the feed to Nifty spot, the near- and next-month futures, the user's legs and the chain strikes near ATM.
  2. Load about 600 daily sessions and 8 sessions of 5-minute bars at start, so the history served already carries both Kalman lines past their 300-bar warm-up (KTD5). Fill missing bars from intraday history after a gap.
  3. The compute pass (KTD1):
     - computes market numbers apart from positions (R258);
     - checks the feed's last-packet age for staleness;
     - detects a wall-clock jump as sleep and sends one message on wake.
  4. `/state` carries the snapshot plus the last 4 sessions of 5-minute bars, daily bars and both Kalman series, so the screen can draw after a reload.
  5. Fetch participant OI from 19:00 to 22:00 every 10 minutes while running, and on start for missed trading days.
  6. n8n:
     - drains insights and status messages from `/tick` with the cursor of KTD1, kept in workflow static data;
     - adds an evening trigger every 10 minutes from 19:00 to 22:30 IST on weekdays, so the participant OI message and any after-hours status message arrive the same evening;
     - adds a participant OI message;
     - the 15:35 summary reads `/state`, so it no longer drains the outbox.
  7. In the README:
     - add `DHAN_TOKEN_FILE`;
     - wrap the run command in `caffeinate -i`;
     - document the subscription prerequisite.
- **Patterns to follow:** `DataSource` Protocol plus `Fake` in `test_monitor.py`; the real-server fixture for the key check.
- **Test scenarios:**
  - A `/tick` with the cursor the previous call returned gets no item it already got. A `/tick` that repeats the old cursor, as after a failed Telegram send, gets the same items again.
  - A restart after items were returned but before they were acknowledged re-sends only those items, and none that were acknowledged.
  - A compute loop that raised and stopped makes `/tick` return an error within one stale interval.
  - `/state` called many times never empties the outbox.
  - Restart from the state file: no alert or insight is re-sent, and the straddle reference survives.
  - A positions failure leaves straddle, PCR, max pain, basis and Kalman in the snapshot, and marks book and guards as off.
  - No packet for 30 s during the session gives exactly one stale message, and a packet clears it.
  - A clock jump of 20 minutes gives one asleep-from–to message and a bar fill request.
  - A holiday start builds no bars and sends no insights.
  - A late start at 11:00 sets the straddle reference from history at 09:20, labelled trade-based.
  - The `/state` and `/tick` payloads never contain the token or client id (asserted over the serialised JSON).
  - n8n workflow Code-node JS, run in node against two recorded `/tick` payloads, sends each insight once.
- **Verification:**
  - The full suite passes.
  - Mutating the drain, the persistence or the positions isolation fails a test.
  - One live market session runs with Telegram messages received (the trader runs it).

### PR2: Chart slice and local cockpit screen

Waits on: PR1, merge order only (U11 is built against PR1's `/state` contract); PR #21, needed before U9 can land, because U9 amends its tokens.

Reason for a separate PR: the backend has to reach the trader's daily use before the screen is ready. PR1 is usable on its own through Telegram.

### U9. Design amendment for cockpit chart roles

- **Goal:** `DESIGN.md` §8 gains colour roles and cues for the Kalman fast and slow lines, crossover markers, straddle decay, basis and PCR. The cockpit's six states get copy.
- **Requirements:** R265, R267.
- **Dependencies:** PR #21 merged.
- **Files:**
  - `DESIGN.md`
  - `apps/desk/src/cockpit/content.ts`
- **Approach:**
  1. Run the ui-ux-pro-max pass first, then the impeccable review, per `CLAUDE.md`.
  2. Every element gets a colour role and never colour alone (chart colour ruling); the fast and slow Kalman lines differ by a non-colour cue too. Chart tags follow `tag(full, definition, short)`.
  3. The pass settles and writes into `DESIGN.md` and `content.ts`:
     - rail card order, mapped to the §8.3 card types;
     - the precedence of the six states and whether each keeps the last data with its age;
     - the per-number tags for stale, proxy, EOD "as of" and "not backtested";
     - the daily and 5-minute timeframe switch and its default;
     - how session breaks show;
     - the live-region policy, which announces only new insights.
- **Test expectation:** `apps/desk/test/copy-rules.ts` passes on the new copy. Screenshots come in U11.
- **Verification:** impeccable review findings are fixed or explicitly rejected.

### U10. Chart engine slice in packages/chart-ts

- **Goal:** the first slice of the real chart engine: candles, line series, point markers, horizontal levels, crosshair and a time axis, on Canvas2D.
- **Requirements:** R265 (KTD11).
- **Dependencies:** U9.
- **Files:**
  - `packages/chart-ts/` (new package)
  - `tools/benchmarks/renderer/src/custom.ts` (read, not changed)
  - `packages/chart-ts/test/*.test.ts`
  - root `package.json` workspace entry
- **Approach:**
  1. Lift the spike's candle and crosshair drawing.
  2. Add line series and markers coloured by §8 roles.
  3. Keep the frame budget the renderer decision set, and keep three.js and HyperFrames off the chart pane.
  4. Use the interface names from charts plan U9 so later work extends it rather than replacing it.
- **Patterns to follow:** `tools/benchmarks/renderer/src/types.ts` (`setBars`, `update`, `setCrosshair`, `setRange`); charts plan U9.
- **Test scenarios:**
  - Price-to-pixel mapping round-trips for a known range.
  - A line series with leading empty values draws nothing before its first value.
  - A marker on a bar outside the visible range is not drawn.
  - An `update` of the last bar redraws only that bar's region.
- **Verification:** unit tests pass under `node --test`. The benchmark harness gets a `chart-ts` entry beside `custom.ts`, and its frame time is recorded within the renderer decision's budget.

### U11. Local cockpit screen

- **Goal:** the desk screen for R265–R267, reachable only when enabled locally.
- **Requirements:** R265–R267, R269 (KTD3).
- **Dependencies:** U8, U10.
- **Files:**
  - `apps/desk/src/app/cockpit/page.tsx`
  - `apps/desk/src/app/api/cockpit/state/route.ts`
  - `apps/desk/src/cockpit/`
  - `apps/desk/test/cockpit.test.ts`
  - `apps/desk/e2e/cockpit.spec.ts`
- **Approach:**
  1. The page polls the server route every few seconds.
  2. Route and page are gated per KTD3. The route adds the key on the server, and the cockpit dev script binds 127.0.0.1.
  3. Layout follows `DESIGN.md` §8.4 as written: 64 px dock, workspace and 360 px rail. Below 1024 px the rail becomes the bottom sheet with the newest insight in its head, below 768 px there is the pane switcher, and at 375 px one chart.
  4. Five states come from the snapshot's status fields. Monitor down is set by the route when the monitor refuses the connection or times out.
- **Patterns to follow:**
  - `apps/desk/src/app/api/capabilities/[name]/route.ts`
  - `apps/desk/src/desk/shell.tsx` (`Rail`, `Column`, `Alert`)
  - copy in `content.ts`
- **Test scenarios:**
  - The route and the page both return 404 when `COCKPIT_MONITOR_URL` is unset.
  - The route rejects a request whose Host is not `localhost` or `127.0.0.1`.
  - The route forwards the key and the browser response never contains it.
  - A monitor that refuses the connection shows the monitor-down state.
  - Each of the six states renders its copy from a recorded snapshot.
  - The chart shows both Kalman lines and a crossover marker from a recorded `/state` payload.
  - A "warming up" series shows no Kalman value.
- **Verification:**
  - Unit and e2e tests pass.
  - Screenshots at 375, 768 and 1280 in light and dark, with what is not stock SaaS stated per viewport.
  - impeccable findings fixed.

---

## Verification Contract

| Gate | Command | Applies to |
|---|---|---|
| Python tests | `uv run pytest -q` | every unit with Python |
| Lint and format | `uv run ruff check .` and `uv run ruff format --check .` | every unit with Python |
| Types | `uv run pyright` | every unit with Python |
| Desk unit tests | `pnpm --filter desk test` | U9–U11 |
| Desk types and lint | `pnpm --filter desk typecheck` and `pnpm --filter desk lint` | U9–U11 |
| Desk e2e | `pnpm --filter desk e2e` | U11 |
| Mutation proof | break the code each requirement describes and show its test fails, then restore | every feature-bearing unit |
| I/O failure proof | failure induced through a real socket or closed port, failing against a reverted fix | U3, U8 |
| Review | `ponytail:ponytail-review` on the full diff | before each merge |

Rules from `CLAUDE.md` hold throughout: pyright strict, ruff line 100, no suppressions, `golden` marker on golden tests, nothing claimed without the command and its output.

## Definition of Done

- Every unit's verification passes, with commands and output recorded in `.claude/work/PROGRESS.md`.
- PR1 has run through one live market session on the trader's laptop with Telegram messages received, or that session is listed as NOT RUN.
- PR2 screenshots exist at 375, 768 and 1280 in light and dark.
- `ponytail:ponytail-review` has run on each PR's full diff, with each finding fixed or explicitly rejected.
- No code from abandoned approaches is left in the diff.
- UNVERIFIED items still open are listed in the PR description:
  - feed byte offsets, if no real frame was captured;
  - whether `/charts/intraday` serves Nifty spot (segment IDX_I);
  - the websocket library and its release date (KTD12);
  - the indicator licence, read from a port's copy, not from TradingView;
  - the 2027 holiday list.

## Sources and Research

- Repo patterns, plan ID map and Kalman source: research port `research/swing-screeners/swing.py` on `claude/upbeat-hermann-e35a41`; chartmath registry `packages/chartmath/src/axiom_chartmath/indicators/registry.py`; renderer spike `tools/benchmarks/renderer/src/custom.ts`; desk route pattern `apps/desk/src/app/api/capabilities/[name]/route.ts`.
- Dhan v2 docs (checked 2026-11-22): live market feed and annexure codes, `/charts/intraday`, instrument list `https://images.dhan.co/api-data/api-scrip-master.csv`, Data API subscription and 24 h token. https://dhanhq.co/docs/v2/
- NSE participant OI file `fao_participant_oi_DDMMYYYY.csv` under `nsearchives.nseindia.com/content/nsccl/`, fetched live 2026-11-22. It is published around 19:00–19:55 IST and needs a browser User-Agent.
- Kalman Trend Levels [BigBeluga] licence CC BY-NC-SA 4.0, read from a third-party port's copy of the source header (UNVERIFIED against TradingView, which blocked the fetch).
- Related plans: options wizard R242, R248–R250, KTD6, KTD11, U12–U18; charts plan U9, U12, U14, U15, R165–R171; platform plan R72, R114, R115, U11.
