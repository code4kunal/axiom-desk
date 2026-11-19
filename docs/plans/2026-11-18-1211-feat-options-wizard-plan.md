---
title: Options Wizard - Plan
type: feat
date: 2026-11-18
topic: options-wizard
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# Options Wizard - Plan

## Goal Capsule

- **Objective:** The user trades Nifty and liquid Nifty-stock options and futures with cruise control. Before entry they see valid greeks, payoff and the evidence behind a setup. While a position is open they see its live risk, the big positions around it and a tentative path to expiry, and they get alerts only from rules that passed a strict historical gate, plus hard-risk guards labelled as not backtested.
- **Means:** One rulebook of strategies, each defined once as a spot price-action trigger, corroborating options and positioning factors, entry structure, adjustments and exits. A strategy lab backtests that rulebook. A live cockpit on Dhan market data runs the same rulebook against the user's positions. The cockpit ships first and archives its own minute snapshots from day one. The lab follows.
- **Product authority:** Extends `docs/plans/2026-11-12-1110-feat-axiom-desk-platform-plan.md` (the platform plan) units U5, U18 and U19, and builds on platform R68, R72, R83, R86–R93, R110, R114 and R115. It reuses the positioning detectors from `docs/plans/2026-11-13-2300-feat-axiom-charts-plan.md` (R169); the spot pattern detectors (KTD11) are new and shared with equity charts. New IDs continue the shared sequences: R227+, F16+, AE35+. Where this contract and the platform plan disagree, the platform plan stands until an amendment is accepted. The full-universe EOD screener, the trade recorder, auto-execution and client use are not active scope (see How This Work Fits Together).
- **Open blockers:**
  - None of the three data sources has passed its reconciliation pull (R229).

---

## Product Contract

### Summary

A strategy lab and a live cockpit share one rulebook of Nifty and stock option strategies. The lab backtests each strategy on NSE bhavcopy, Breeze and Dhan history and promotes only those that pass the user's gate. The cockpit shows valid greeks, IV versus RV, VRP, big positions and an expiry path for the user's positions and candidate trades, and it drafts orders the user confirms with one tap.

### Problem Frame

The user trades Nifty and stock options with Opstra, FnOTrader, AlgoTest and their own reading of spot and option charts, and runs VRP strategies. These tools find and backtest trades, but none gives real-time control after entry: live greeks, live IV against realised volatility, and a signal for when to adjust or exit. The user's trades therefore run as take-and-forget, which is the opposite of how they want to manage them.

AlgoTest's backtests do not solve this either. They let parameters be tuned until the past looks good, they evaluate entries mostly on time or fixed-delta rules, and nothing tells the user whether a strategy clears a pass/fail bar. A backtest whose rule differs from the rule watched live gives the user no reason to trust the live alert.

The user's prior research shows the bar is hard to clear. About 168 stock-strategy variants failed a similar gate (`research/strong-stock-backtest/ATTEMPTS.md` on branch `research/strong-stock-backtest`). Options add a specific trap: short premium wins 70–85% of trades until one gap day erases months of gains, so win rate alone selects for blow-up risk.

### Key Decisions

- **Strict gate with tail caps, not win rate alone.** Governs R237. (session-settled: user-directed — chosen over a win-rate-only gate and over an expectancy/Calmar gate with no win floor: win rate alone selects short-premium strategies that blow up on gap days.)
- **Personal use only.** Governs R243. (session-settled: user-directed — chosen over serving clients or subscribers: client signals need SEBI RA registration and the platform's R60/R62 gate.)
- **Lab plus live cockpit in this plan; the full-universe EOD screener moves to the next plan.** Governs R242–R250. (session-settled: user-directed — chosen over lab plus EOD screener and over all three together: the user's pain is managing open trades live, not finding entries.)
- **Alert plus one-tap draft; no order leaves without the user.** Governs R243. (session-settled: user-directed — chosen over alerts only, auto-executed exits and full auto: a bad tick or stale feed must never trade real money unattended.)
- **Rules run at the frequency they were tested at; risk guards run live.** Governs R242. (session-settled: user-directed — chosen over firing every rule intraday with a label and over buying minute data first: a daily-close backtest says nothing about a rule checked every minute.)
- **One rulebook for lab and cockpit, cockpit shipped first.** Governs R233, R241. (session-settled: user-directed — chosen over lab-first and over adding the trade recorder now: one definition stops backtest and live behaviour drifting apart, and shipping the cockpit first relieves the live-control pain while its archive builds intraday history.)
- **Dhan for live data and orders; Breeze and Dhan for minute history; bhavcopy for EOD history.** Governs R228, R243. (session-settled: user-directed — chosen over Zerodha Kite Connect: Kite provides no greeks and no expired-contract history.)
- **Greeks, IV and probabilities come from Axiom's own fitted surface; broker greeks are a cross-check.** Governs R227. Follows platform R68 and the user's requirement that every view used to take a trade be valid.
- **A spot price-action pattern triggers; options and positioning factors only corroborate.** Governs R234. The user directed this. Its one challenge: pattern catalogues invite multiple-testing false positives (40+ patterns times thresholds), so every pattern-plus-corroboration combination is pre-registered and counted per R236 and must pass R237 like any other strategy.
- **Telegram carries alerts to the phone.** Governs R250. (session-settled: user-approved — proposed over browser and desktop notifications only, with the third-party exposure of position details stated; the user confirmed.)

```mermaid
flowchart TB
  RB[Rulebook: trigger, corroboration, entry, adjustments, exits]
  RB --> LAB[Strategy lab: backtest on bhavcopy, Breeze, Dhan history]
  LAB -->|passes gate R237| PROMO[Promoted strategies]
  LAB -->|fails| LOG[Attempts log R236]
  PROMO --> CK[Live cockpit on Dhan data]
  RB -. same definition .-> CK
  SURF[Fitted surface R227] --> LAB
  SURF --> CK
  CK --> ARC[Minute snapshot archive R231]
  ARC -. future intraday history .-> LAB
  CK --> AL[Alerts with draft basket R243]
```

### Requirements

**Data and validity**

- R227. Every greek, IV, probability and payoff shown in the cockpit, the pre-trade view or a backtest derives from the platform R68 fitted surface; broker-supplied greeks are shown only as a cross-check, and a disagreement beyond tolerance is flagged.
- R228. Live market data comes from the Dhan Data API; history comes from NSE F&O bhavcopy (EOD, 2016 onward), ICICI Breeze (per-contract minute bars, about 3 years) and Dhan (minute bars relative to the at-the-money strike, about 5 years).
- R229. A data source is used only after a reconciliation pull of at least one expired Nifty contract matches that day's bhavcopy close within tolerance, and the result is recorded.
- R230. A strike whose quote is stale, has no trades or has a spread past threshold is marked as low quality wherever it feeds a greek, a payoff or a backtest fill, never shown as a clean value.
- R231. From the cockpit's first session, minute snapshots of the chain, the fitted surface and every computed feature are archived for the whole universe (extends platform R110).
- R232. The universe is the Nifty index plus a dated list of liquid F&O stocks chosen by a stated liquidity rule.

**Rulebook**

- R233. A strategy is one versioned definition containing its trigger, its corroboration requirement, its entry structure, its adjustment rules and its exit rules, and the lab and the cockpit consume that same definition.
- R234. A strategy's entry trigger is a spot price-action pattern from a new spot pattern catalogue shared with equity charts (KTD11); the positioning corroborators reuse the charts plan R169 detectors; IV, VRP, skew, term structure, OI build-up and big positions (R248) only corroborate, and the strategy states how many must agree.
- R235. Futures appear in strategies as legs and hedges.

**Strategy lab**

- R236. Every strategy and variant is pre-registered before its first run, every run is counted, and every failure is logged with its stats.
- R237. A strategy passes the gate only when it shows, on the development period and separately on a holdout opened once: win rate ≥70%, positive expectancy after costs and slippage, max drawdown ≤15%, worst trade ≤3× the average win, Calmar ≥1.5, and at least 30 trades in each period. Drawdown, CAGR and Calmar are measured against a fixed rupee capital per lot that the strategy pre-registers (R236) before its first run.
- R238. Backtests use the contract specs, lot sizes and expiry rules of each date (platform U5), price fills with bid-ask costs, and split results at SEBI rule-change dates.
- R239. Positional (2–6 weeks) and swing (3–10 days) strategies are tested on bhavcopy; intraday strategies are tested on minute history; every result names its source and sampling frequency.
- R240. Each strategy's result carries the platform evidence card (R86–R93) plus the gate metrics, broken out by period and regime.
- R241. Only strategies that pass R237 reach the cockpit as strategy rules.

**Live cockpit**

- R242. Each promoted rule is evaluated at the frequency it was backtested at (15:15 for daily-close strategies, the tested bar interval for intraday ones), and each such alert carries the strategy's stats; hard-risk guards (max loss, delta and gamma limits, VRP turning negative) are evaluated live and labelled as not backtested.
- R243. Every rule or guard alert carries a drafted order basket for the user's Dhan trading account, and no order is sent without the user's confirmation.
- R244. The cockpit shows the user's open positions, per position and for the whole book, with greeks, IV against RV, VRP, payoff, P&L and distance to breakevens, refreshed live during market hours.
- R245. A pre-trade view shows the same greeks, payoff and scenario views for a candidate trade before it is placed.
- R246. When a promoted strategy's trigger fires on the universe and its corroboration requirement is met, the cockpit raises a setup alert listing each corroborating factor as agreeing or disagreeing.
- R247. Stock-option positions warn about expiry-week physical delivery and F&O ban-list status.

**Big positions**

- R248. Every session the cockpit tracks the largest positions in the universe live: strike-wise OI build-up and unwinding with its classification, the largest OI changes, and participant-wise OI (platform R72) once NSE publishes it, and it highlights those near spot or near the user's strikes.

**Expiry path**

- R249. For each expiry of a position or watched underlying, the cockpit shows a tentative movement plan: the expected-move range to expiry from the surface (platform R115), pin and max-pain zones and big-OI walls (platform R114), and how often past expiries closed inside that range.
- R250. Alerts reach the user's phone through Telegram and appear in the desk.

### Key Flows

- F16. Pre-market and session start
  - **Trigger:** The user logs in to Dhan (and Breeze, when used) in the morning.
  - **Steps:** The cockpit loads positions, fits the surface, starts the snapshot archive, refreshes big positions and the expiry path, and arms guards; promoted rules are armed once the lab ships (PR2).
  - **Outcome:** Cockpit live; any source that fails to connect is shown as stale, and rules depending on it are suspended.
  - **Covered by:** R228, R231, R242, R248, R249
- F17. Setup to trade
  - **Trigger:** A promoted strategy's spot pattern fires and its corroboration requirement is met.
  - **Steps:** A setup alert arrives with factors and stats; the user opens the pre-trade view, reviews greeks, payoff, big positions and the expiry path, and confirms the drafted basket or dismisses it.
  - **Outcome:** An order the user confirmed, or a dismissed setup that stays logged.
  - **Covered by:** R233, R234, R243, R245, R246
- F18. Managing an open position
  - **Trigger:** A position is open.
  - **Steps:** Guards evaluate live; promoted management rules evaluate at their tested frequency; a firing produces an alert with a drafted adjustment or exit basket; the user confirms or ignores it.
  - **Outcome:** Adjustments happen only on rules that passed the gate, or on labelled guards.
  - **Covered by:** R242, R243, R244, R247
- F19. A strategy through the lab
  - **Trigger:** The user, or Claude on the user's request, proposes a strategy.
  - **Steps:** Pre-register; run on the development period; if it passes, open the holdout once; record the evidence card; promote or log the failure.
  - **Outcome:** A promoted strategy in the rulebook, or a logged failure.
  - **Covered by:** R236–R241

### Acceptance Examples

- AE35. **Covers R242.** **Given** a promoted daily-close rule "roll the untested side when short-call delta exceeds 0.30", **when** delta crosses 0.30 at 11:40 and falls back to 0.27 by 15:15, **then** no rule alert fires that day.
- AE36. **Covers R242, R243.** **Given** a max-loss guard on a short strangle, **when** loss crosses the limit at 10:05, **then** an alert fires at once, labelled as a guard that is not backtested, with a drafted exit basket and no order sent.
- AE37. **Covers R237, R241.** **Given** a strategy that passes every gate metric on the development period, **when** its holdout win rate is 66%, **then** it is not promoted, its failure is logged, and the holdout stays closed to further variants of it.
- AE38. **Covers R234, R246.** **Given** a strategy requiring two of three corroborating factors, **when** its spot pattern fires with only IV rank agreeing, **then** no setup alert is raised and the event is kept in the setup log.
- AE39. **Covers R227, R230.** **Given** a stock-option strike with no trades for 40 minutes, **when** it is a leg in the pre-trade view, **then** its greeks come from the surface, the leg is marked low quality, and any Dhan greek that disagrees beyond tolerance is shown as a flagged cross-check.
- AE40. **Covers R247.** **Given** an open short put on a stock in expiry week, **when** the cockpit loads, **then** it warns about physical delivery and shows the stock's ban-list status.
- AE41. **Covers R238.** **Given** a backtest spanning November 2024, **when** results are reported, **then** periods before and after the weekly-expiry change are reported separately, each with the lot sizes of its own dates.

### Success Criteria

- Running a backtest twice on the same pre-registered definition and data produces identical stats.
- Over the cockpit's first three months, the share of expiries closing inside the R249 range is reported next to the range's stated probability, so the user can see whether the expiry path is calibrated.

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan covers the strategy lab and the live cockpit. The breakdown below is the current understanding, not a committed roadmap.

- Full-universe EOD screener (positional and swing entries across all F&O stocks)
  - Depends on this plan's rulebook and promoted strategies (R233, R241).
  - Still to decide: whether the cockpit's setup alerts on the liquid universe (R246) already cover enough of it.
- Trade recorder (logs the user's own trades and adjustments with full market state, then backtests the user's habits)
  - Depends on the cockpit (R244) and its archive (R231).
  - Can proceed independently of the EOD screener.
- Intraday strategies on the cockpit's own archive
  - Depends on R231 accumulating enough history; Breeze and Dhan history cover the gap until then.
- Client distribution
  - Depends on SEBI RA registration and the platform R60/R62 gate; outside current intent.

### Scope Boundaries

- Deferred for later: the full-universe EOD screener, the trade recorder, auto-execution of any order, standalone futures trend systems, and order-flow or footprint inputs (charts plan, blocked on the G1 tick feed).
- Outside this product's identity: tips or calls without an evidence card, and any signal shown to anyone but the user.

### Dependencies / Assumptions

- A Dhan Data API subscription (about ₹499 a month per a third-party page; UNVERIFIED). The user trades through Dhan and holds an ICICI account for Breeze history.
- Each data source needs a manual login each morning; automating broker logins likely breaks broker terms (UNVERIFIED).
- Alerts through Telegram expose position details to a third-party service; the user accepted this.
- Dhan's expired-option history is relative to the at-the-money strike, so it cannot replay a fixed far out-of-the-money strike; Breeze per-contract history covers that case where it works.

### Outstanding Questions

**Deferred to Planning**

- The liquidity rule and the starting stock list for R232.
- The corroboration factor set for R234 (the starting pattern catalogue is settled in KTD11).
- The tolerances for R227's cross-check, R229's reconciliation and R230's quote quality.
- Whether SEBI's 2025 retail-algo framework requires broker algo tagging for API orders the user confirms by hand, checked before any order code.
- Dhan and Breeze token lifetimes, rate limits and current pricing.

### Sources / Research

- `docs/plans/2026-11-12-1110-feat-axiom-desk-platform-plan.md`: units U5, U18 and U19; R68 (fitted surface), R72 (participant OI), R83 (options backtester), R86–R93 (evidence card), R110 (archive and SEBI split dates), R114 and R115 (positioning panel and expected-move bands).
- `docs/plans/2026-11-13-2300-feat-axiom-charts-plan.md`: R169 (F&O detector catalogue), R173 (pattern twins).
- `docs/research/2026-11-12-options-literature.md`: VRP gauge (India VIX squared minus realised variance) and real-world versus risk-neutral probability.
- `docs/research/2026-11-12-options-benchmark.md`: AlgoTest, Opstra and FnOTrader capabilities and gaps; the evidence-card proposal (line 267).
- `docs/research/2026-11-14-market-profile-order-flow-patterns.md`: multiple-testing risk across pattern catalogues.
- `research/strong-stock-backtest/ATTEMPTS.md` on branch `research/strong-stock-backtest`: pre-registration and attempt-logging practice.
- Dhan option chain and expired options docs: https://dhanhq.co/docs/v2/option-chain/ and https://dhanhq.co/docs/v2/expired-options-data/
- ICICI Breeze FAQ: https://icicidirect.com/faqs/f-and-o/what-is-trading-apis

---

## Planning Contract

Product Contract preservation: everything above this line is the confirmed brainstorm output. Planning changed none of it. R/F/AE IDs are cited, never renumbered.

### Key Technical Decisions

- **KTD1. Pricing and surface live where the platform plan puts them; options rules get one new package.** Black-76, IV, forward, surface and greeks go in `packages/quant` (`axiom_quant`), as platform U9 specifies. RV/VRP, positioning, expiry path, rulebook, backtester and the pure gate rules go in a new `packages/options` (`axiom_options`). Neither package does I/O, so golden tests stay deterministic.
- **KTD2. Data lives in `packages/data` (`axiom_data`), as platform U5–U7 specify.** It holds the dated F&O rules (`fno_rules.py`), the vendor adapters under `vendors/` (bhavcopy legacy + UDiFF, Breeze, Dhan, NSE participant OI), reconciliation, the Parquet archive and the registration ledger store. All network and file access lives here. Tests replay recorded responses and never hit a broker.
- **KTD3. Black-76 on an implied forward from put-call parity per expiry (platform KTD10).** No dividend guess (R227). The same-expiry future price is a cross-check on the parity forward. The discount rate is a flat config constant, used only for discounting.
- **KTD4. Surface: SSVI per expiry on filtered mids, with butterfly and calendar checks (platform KTD10).** Points flagged by R230 are dropped. When a fit fails its checks, that expiry shows "surface unavailable", never raw per-strike IV. Greeks and probabilities are read off the fitted surface. Broker greeks are shown as a flagged cross-check when they disagree beyond tolerance (R227).
- **KTD5. Storage: the archive is Parquet (platform KTD8), partitioned by date and underlying and queried with DuckDB.** These are two new dependencies (`duckdb`, `pyarrow`). The platform's time-series store benchmark (platform U7) is not built yet, so DuckDB over Parquet stands in until it is. The existing SQLite store stays the system of record for runs, audit and the registration ledger.
- **KTD6. `services/cockpit` is a single long-running asyncio process on the Mumbai static-IP VPS.** It handles the Dhan websocket, the minute snapshot archive, guards and alerts. The desk reads it through `services/api` capabilities (platform registry), and nothing calls the broker from the browser. `services/api` runs on the same VPS and reaches the cockpit over a local Unix socket; the cockpit has no public listener. Only the cockpit holds broker tokens and calls the Dhan order API.
- **KTD7. Order confirmation happens only in the signed-in desk.** Telegram messages carry a deep link and no order action.
  - Two capabilities. `options_drafts` (permission WRITE_DRAFT) lists and reads drafts. `options_confirm_draft` (permission CONFIRM_TICKET, `human_only_reason` set, no agent binding) takes only a draft ID. It reuses the platform's recent-auth check for ticket confirmation.
  - The cockpit places only the basket it stored under that draft ID, never legs sent by the client. The draft ID is the idempotency key.
  - Draft states: drafted (countdown shown), expired, submitting, placed, rejected (broker reason shown), partial, dismissed (logged). A draft expires 120 s after drafting. An expired draft is never confirmed; the user re-drafts on current quotes in one tap, and a guard's exit draft re-drafts automatically while its breach lasts.
  - The confirm sheet shows legs, limit prices, lots, net premium, max loss, and the guard or rule label with its stats, behind one primary confirm action. A Telegram deep link lands on this sheet after sign-in.
- **KTD8. Two-tier rule clock (R242).**
  - Promoted rules are evaluated on their backtest bar close (15:15 IST for EOD rules).
  - Hard-risk guards run on every tick batch, with a 1 s coalescing window.
  - Guard alerts are labelled "not backtested".
- **KTD9. Holdout lock in code (R236/R237).** The registration ledger is append-only (SQLite). `open_holdout(family)` fails if that family has an opening already. The family key is derived from the rulebook definition (trigger pattern, underlying, entry structure), never a user label. One global holdout window is fixed for all families when the ledger is created. Every promotion's evidence card shows the total number of holdout openings across all families.
- **KTD10. EOD fills = settle ± modelled half-spread.**
  - The half-spread is set per moneyness/DTE bucket.
  - Buckets are calibrated at the 75th percentile from the cockpit archive only. Breeze is used too only if its history is verified to carry bid/ask (UNVERIFIED).
  - Before the calibration window, the half-spread is scaled per bucket by that period's traded-contract volume against the calibration period's, and the scaling is recorded on the evidence card.
  - Every EOD result is stamped `spread=modelled`, and pre-archive periods `spread=extrapolated` (R238).
  - Bhavcopy-only results are stamped `signal=close`. For the years Breeze minute bars cover, each EOD rule is also run with its signal on the 15:15 bar and its fill on the next bar, and the gate must pass on that 15:15 variant too. That is how the rule runs live.
- **KTD11. Pattern detectors go in `packages/chartmath/patterns`.** They are shared with the equity charts (R234). The first catalogue has six detectors:
  - range breakout
  - pullback-in-trend
  - failed breakdown
  - inside-bar break
  - ORB (intraday)
  - gap-and-hold (intraday)

  Each detector is a stepper, matching the indicator registry.

### High-Level Technical Design

```mermaid
flowchart LR
  subgraph VPS[Mumbai static-IP VPS]
    WS[Dhan websocket] --> CK[services/cockpit]
    CK --> AR[(Parquet archive)]
    CK --> SF[axiom_quant surface + greeks]
    SF --> GD[guards + promoted rules]
    GD --> AL[alert + draft basket]
  end
  AL -->|deep link| TG[Telegram]
  AL --> API[services/api capability]
  API --> DESK[apps/desk cockpit page]
  DESK -->|confirm draft id| API -->|place basket| DHAN[Dhan order API]
  BHAV[NSE bhavcopy] --> LAB[lab backtester]
  BRZ[Breeze minute history] --> LAB
  AR --> LAB
  LAB --> GATE[gate + holdout lock] -->|promote| GD
```

## Implementation Units

PR1, the cockpit: U1–U13 plus U15 (rulebook schema), so the cockpit consumes the one rulebook from day one. PR2, the lab: U14 and U16–U19. PR2 waits on PR1 merge, because the lab replays the cockpit archive and reuses U1–U3. PR1 arms guards only; promoted rules and setup alerts go live at PR2 merge.

- **U1. Black-76 pricing, greeks, IV inversion.** `packages/quant/src/axiom_quant/pricing.py`, `greeks.py`
  - Covers R227.
  - Provides price, delta, gamma, vega, theta, and IV by safeguarded Newton with a bisection fallback.
  - Golden tests: Hull's futures-option example, put-call parity, IV round-trip.
- **U2. Parity forward + SSVI surface fit + arbitrage checks.** `axiom_quant/forward.py`, `surface.py`. Covers R227 and R230. KTD3, KTD4. Golden test on a fixed synthetic chain.
- **U3. Dated contract specs + bhavcopy loader.** `axiom_data/fno_rules.py`, `vendors/bhavcopy.py`
  - Covers R228 and R238.
  - The spec table holds lot sizes, expiry weekday and weekly-expiry availability, each with an effective date.
  - Reads both the legacy and the UDiFF formats (the UDiFF F&O filename is UNVERIFIED until the first pull).
- **U4. Dhan client.** `axiom_data/vendors/dhan.py`. Covers R228 and R243.
  - Token renewal before expiry. The morning login runs the broker's own consent or redirect flow, with its callback ending on the cockpit. The token lives only in cockpit memory or a root-only 0600 file. It never passes through `services/api` and is never written to SQLite, Parquet, audit or logs. Any desk capability that starts a login is human-only and returns status only.
  - Option chain throttle: 1 request per 3 s per key.
  - Websocket subscribe, up to 5000 instruments.
  - Draft basket and place basket.
  - Order rate limits are UNVERIFIED. Placement is capped at 5/s, below the 10/s algo threshold.
  - The secret is read only from the environment on the VPS and never logged.
- **U5. Breeze history client.** `axiom_data/vendors/breeze.py`. Covers R228. 1-min per-contract history with a 5000 calls/day budget counter.
- **U6. Reconciliation + quote quality.** `axiom_data/reconcile.py`. Covers R229 and R230.
  - Dhan and Breeze closes are reconciled against bhavcopy settle.
  - The tolerance is fixed before the first pull: the larger of one tick and 0.5% of the bhavcopy close.
  - The sample covers a Nifty weekly, a Nifty monthly and one stock-option contract, each at ATM and a far-OTM strike.
  - Quotes are flagged when the spread is past threshold, the quote is stale, or there were no trades in the lookback window (R230).
- **U7. Snapshot archive.** `services/cockpit/archive.py`. Covers R231. KTD5. One-minute chain snapshots from the websocket only, with the fitted surface parameters. A strike window (ATM ± N strikes per expiry in scope) and the R232 universe size keep subscribed instruments under 5000, checked against Dhan's per-user connection limit (UNVERIFIED) before PR1. The window is recorded in the archive metadata.
- **U8. Book, live RV/IV/VRP, hard-risk guards.** `axiom_options/book.py`, `vol.py`, `guards.py`. Covers R242, R244 and R245.
  - Position greeks are aggregated per leg and for the whole book, including futures legs (R235).
  - Pre-trade "what-if" runs on the same functions.
  - Each slice is seeded at session start from the prior day's bhavcopy-settle fit, marked stale. When a position's surface is unavailable, U8 raises a labelled "guard blind" alert for that position instead of skipping its delta and gamma checks.
- **U9. Big positions.** `axiom_options/positioning.py`, `axiom_data/vendors/participant_oi.py`. Covers R248.
  - OI build-up classification: long and short build-up, unwinding, short covering. This is the charts plan R169 detector, built once in a module both plans import. The cockpit never keeps its own copy.
  - Top OI changes.
  - Highlights near spot or the user's strikes.
  - The participant file is marked stale if its download is blocked.
- **U10. Expiry path.** `axiom_options/expiry.py`. Covers R249.
  - Expected move from ATM straddle and surface.
  - Max pain and OI walls.
  - Historical hit rate of the expected-move band from bhavcopy.
- **U11. Alerts + order flow.** `services/cockpit/alerts.py`, API capability `options.drafts`. Covers R243 and R250. KTD7. Telegram bot sends text and a link only.
  - The bot token follows the Dhan secret rules. The bot sends only to one chat ID pinned in config and ignores every inbound update.
  - An alert is keyed by (rule or guard, position). It notifies once per breach, until it is acknowledged or the condition clears, and re-notifies only on escalation.
  - The alert list is ordered guard, then management rule, then setup. Each row is open, acknowledged, dismissed or expired. Setup events that fail corroboration (AE38) go only to the setup log.
- **U12. Desk cockpit page.** `apps/desk/src/app/desk/options/`. Covers R244–R249 views.
  - The design pipeline runs first: ui-ux-pro-max, then impeccable.
  - Screen map:
    1. The alert strip and book-level risk come first.
    2. Per-position rows come second.
    3. For the selected position, its payoff, big positions and expiry path come third.
    4. Pre-trade is a separate mode reusing the same panels.
  - State table: each state has a text label, an icon and a token, and colour is never the only signal. Every live number shows its last-update age. The states are:
    - source stale
    - rule suspended (with its reason and source)
    - low-quality leg
    - surface unavailable
    - participant OI stale
    - market closed
    - guard blind
    - empty book
    - empty big positions
  - Views:
    - The expiry path is a price-axis band. It marks spot, max pain and OI walls, and prints the past-expiry hit rate beside the stated probability.
    - Big positions are a strike ladder, with spot and the user's strikes pinned.
    - Corroborators are a fixed-order checklist with agree, disagree and no-data states.
  - At 375 px:
    - The page shows alerts, book risk and the position list.
    - Payoff and big positions open in a per-position detail view.
    - Tables keep their identifying column.
    - Charts encode profit and loss without relying on colour.
    - Only guard alerts are announced in a live region.
    - Confirm is keyboard reachable, with a visible focus ring and a touch target of at least 32 px.
  - Archify diagrams go in `docs/diagrams/`.
- **U13. Cockpit service + VPS runbook.** `services/cockpit/main.py`, `docs/runbooks/cockpit-vps.md`.
  - Covers static-IP registration with Dhan.
  - A systemd unit.
  - A health check. A watchdog outside the cockpit process (a systemd watchdog plus a separate timer) pages the user on Telegram when the cockpit heartbeat goes silent for 30 s, or the Dhan tick feed goes silent for 30 s during market hours. The page states that guards and rules are not running.
- **U14. Pattern detectors.** `packages/chartmath/src/axiom_chartmath/patterns/`. Covers R234. KTD11.
- **U15. Rulebook schema.** `axiom_options/rulebook.py`. Covers R233 and R235.
  - A versioned pydantic model: trigger, corroborators (minimum count), entry legs, adjustments, exits.
- **U16. Backtester.** `axiom_options/backtest.py`. Covers R238 and R239.
  - Any entry, adjustment or exit leg on a contract with zero contracts traded that day is no fill. The trade is skipped and counted in the ledger, and the evidence card reports the skipped count.
  - Runs EOD on bhavcopy and intraday on Breeze/Dhan minute bars.
  - Uses dated specs, costs and taxes, and the KTD10 fills.
  - Splits are made at the SEBI rule-change dates.
- **U17. Registration ledger + gate.** Pure gate rules in `axiom_options/gate.py`; the append-only ledger store and `open_holdout` persistence in `axiom_data/ledger.py`. Covers R236 and R237. KTD9.
- **U18. Evidence card + promotion.** `axiom_options/evidence.py`. Covers R240 and R241.
- **U19. Promoted-rule evaluator, setup alerts, expiry-week warnings.** `services/cockpit/rules.py`, `setups.py`. Covers R242 (promoted half), R246 and R247. Loads promoted rulebook versions, evaluates adjustment and exit rules on the KTD8 bar-close clock and drafts baskets through U11 (AE35).

## Verification Contract

- Python: `uv run pytest`, `uv run ruff check .`, `uv run pyright`. The maths units carry `golden` tests against independent reference values.
- Broker clients are tested against recorded responses only. A recorded fixture must hold no token or account ID.
- Gate (U17) mutation check: break the holdout lock and confirm the test fails.
- Desk (U12): screenshots at 375/768/1280, light and dark, then the impeccable review.

## Definition of Done

- All units for the PR are merged, and the PR has passed `ponytail:ponytail-review`.
- The R229 reconciliation has passed for every data source before any lab result is quoted.
- No strategy reaches the cockpit without a passed gate on both dev and holdout (R241).
