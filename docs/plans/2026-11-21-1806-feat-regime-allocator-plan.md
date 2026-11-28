---
title: Regime Allocator and Risk Spine - Plan
type: feat
date: 2026-11-21
topic: regime-allocator
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# Regime Allocator and Risk Spine - Plan

## Goal Capsule

- **Objective:** The user runs one rule set that splits ₹10–25L between GARP stocks, the asset-trend ETF book and a Nifty put-spread hedge by market regime. Paper trading shows it loses less than plain GARP (R20) after the frozen backtest clears the R18 bar.
- **Means:** a small regime ladder (approach A) with per-position risk sizing, compared against a volatility-target and drawdown-breaker allocator (approach B) that has no regime call, all in one package that backtest, paper and basket drafting share (KTD1).
- **Product authority:** the user, for personal use only. The regime model, equity book, ETF book, F&O book and allocator could each ship alone; this plan covers only the allocator and risk spine. The other areas are context, not active scope.
- **Open blockers:** the `packages/data` merge gate (KTD18, Open Questions) blocks U1. The order is decided; the merges themselves need the user's go-ahead.
- **Execution profile:** one PR. The pre-registration (U7) is its own commit and lands before any run on real data. The paper run (R19) starts after merge and takes 6 months, so it is outside this PR's Definition of Done.
- **Stop conditions:** stop and ask if parity tests (U1) cannot reproduce the research numbers, if NSE F&O bhavcopy history for NIFTY options cannot be sourced for 2020-07 onward (U2), or if any change would place a real order. Missing India VIX history is not a stop: KTD8's pre-registered two-signal fallback applies.
- **Who finishes:** `ce-work` builds U1–U10. The user approves the branch merge, the pre-registration values, and any negative-result commit, per the backtest commit gate.

---

## Product Contract

### Summary

A regime-aware allocator runs the GARP equity book. Capital that GARP leaves uninvested goes to the asset-trend ETF book, and in risk-off the allocator buys defined-risk Nifty put spreads. Margin of safety works at two layers: a valuation discount on entry, and position stops plus a book drawdown breaker and a cash floor. The rules are frozen and backtested once as a lead, then paper-traded forward for 6 months, and only then drafted as one-tap Dhan baskets the user confirms.

### Problem Frame

Over dev 2020-07 to 2023-12, plain GARP made 41.7% CAGR with a -23.2% max drawdown (Calmar 1.80). That is the best book found in about 214 variants, but the drawdown is too deep to size up with confidence. Every other tool the desk has built is a separate book: the asset-trend ETF book (stable in every window, about 12% CAGR), the Nifty Kalman risk-off gate, and the options pricing work. Nothing decides how capital moves between them or how big each position should be.

Two past results shape this work. Putting GARP inside a regime ladder cut return without improving risk (32.9% CAGR, Calmar 1.66), and a GARP/ETF-trend 50/50 blend did no better (26.7%, Calmar 1.68). Extra entry filters on GARP left only 6–7 names and 54–67% invested, and that cash drag erased the edge. Every historical window is now spent: 2024–26 for GARP and ETF trend, and 2010–15 for 13 books. So no backtest of this allocator can be fully out of sample.

### Key Decisions

- **The allocator and risk spine come first, ahead of the regime model, the F&O book or the execution engine.** It ties together the two edges that already exist. (session-settled: user-approved — chosen over a regime model alone, an F&O book first, or an execution engine first: it is the only area that uses both stable edges.) Governs R1–R27.
- **The pass bar is about risk, not extra return.** The allocator has to beat plain GARP on Calmar and max DD. The 2x Nifty test is dropped for this blend. (session-settled: user-approved — chosen over the full stock gate and a drawdown-first bar: plain GARP already misses 2x Nifty, and the allocator's job is protecting capital.) Governs R18.
- **Execution goes paper first, then one-tap. It never places orders by itself.** (session-settled: user-approved — chosen over auto-orders with caps and paper only: it matches the options cockpit's confirm-ticket rule and keeps the static-IP VPS out of stage 1.) Governs R19, R20, R24.
- **F&O is a hedge only in v1.** (session-settled: user-approved — chosen over hedge plus premium income, or no F&O: no options book has passed its gate yet.) Governs R10–R12.
- **Capital is ₹10–25L.** (session-settled: user-directed — chosen over under ₹10L, ₹25L–1Cr, and above ₹1Cr.) Governs R11.
- **Hedge sizing applies today's ₹15L minimum Nifty contract value across the whole backtest; the hedge stays in v1 even though it will mostly sit idle at this capital.** (session-settled: user-approved — chosen over dropping the hedge from v1 and a capped over-hedge: the backtest must test the book that can trade forward, and the code is ready if capital grows.) Governs R11.
- **Validation is a pre-registered single backtest, with paper trading forward as the real holdout.** (session-settled: user-approved — chosen over walk-forward refitting and paper trading only: every window has been seen, and refitting adds variants.) Governs R16–R20.
- **The backtest window is 2020-07 to 2026-11.** (session-settled: user-approved — chosen over a reduced pre-2020 GARP screen and a two-stage report: the GARP screen needs 5 years of fundamentals, which start at FY2015.) Governs R17.
- **Margin of safety has two layers: valuation and risk.** (session-settled: user-approved — chosen over valuation only or risk only.) Governs R6–R9.
- **Uninvested equity capital goes to the ETF-trend book.** (session-settled: user-approved — chosen over a liquid ETF alone or relaxing the screen: avoids the cash drag that sank earlier GARP timing books.) Governs R4.
- **The regime is a small ladder (A), with approach B as the single pre-registered comparison.** If B matches A on the R18 bar, B ships, because the regime call has not added anything. (session-settled: user-approved — chosen over B alone and the A+B hybrid: A reuses the only signal that cut DD across all 7 screeners, and B tests whether that signal is worth having.) Governs R1, R2, R16.
- **Rebalance timing: GARP monthly; regime state, breaker and stops checked daily at close.** An agent bet the user accepted in the synthesis. Governs R5.
- **Costs are in the gate; capital-gains tax is reported but not gated.** An agent bet the user accepted in the synthesis. Governs R13.

### Requirements

**Regime**

- R1. The regime has three states, risk-on, caution and risk-off, computed daily at close from no more than three signals: a banded Nifty Kalman trend, the India VIX level, and the share of liquid stocks above their 200-day average.
- R2. Regime classification and switching together use no more than 4 free parameters, including any confirmation rule against whipsaw, and every value is fixed in the pre-registration (R16).

**Allocation**

- R3. Each regime state maps to fixed target weights for the GARP equity book, the ETF-trend book and the hedge.
- R4. Capital the GARP book cannot use goes to the ETF-trend book. ETF-trend capital whose assets are all below their 200-day average goes to a liquid ETF.
- R5. The GARP book rebalances monthly. The regime state, the breaker (R8), position stops (R7) and the hedge trigger (R10) are checked every trading day at close.

**Margin of safety**

- R6. A GARP passer is bought only when it trades at the valuation discount fixed in the pre-registration, using fundamentals as they were known on the trade date, with a filing-date lag.
- R7. Each position is sized so that hitting its stop loses no more than a per-position risk budget fixed in the pre-registration.
- R8. When the book falls a pre-registered percentage from its peak, the breaker moves allocation to risk-off weights. It releases only on a fresh, confirmed switch into risk-on after the trip, and the peak resets to the book value at release.
- R9. A pre-registered minimum share of the book is always held in cash or a liquid ETF.

**Hedge**

- R10. In risk-off, the allocator buys defined-risk Nifty put spreads and nothing else in F&O: no naked short options and no premium selling.
- R11. The hedge is sized in whole Nifty lots, and its notional never exceeds the equity book's exposure. When even one lot would exceed that exposure, no hedge is bought and the equity weight moves to the ETF-trend book.
- R12. Hedges roll or close before expiry on a dated calendar of rule changes: lot sizes, expiry weekday, and the November 2024 weekly-expiry cut.

**Costs and data integrity**

- R13. Every backtest and paper trade charges brokerage, STT, stamp duty, exchange fees and slippage. Capital-gains tax is reported separately.
- R14. The stock universe includes delisted names. Where it cannot, the backtest reports how much survivorship bias inflates the result.
- R15. Splits, bonuses and other corporate actions are adjusted for both stock and ETF prices before any signal is computed.

**Validation**

- R16. A pre-registration commit freezes the rules, every parameter, the universe, the cost model, and the comparison books before any result is seen. The comparison books are plain GARP, the GARP/ETF-trend 50/50 blend, and approach B.
- R17. The frozen rules run once over 2020-07 to 2026-11, and results are reported for each calendar year without refitting. The result is labelled a lead: R18 only selects which book goes to paper and never certifies the strategy.
- R18. A book counts as passing only when CAGR is above 20%, Calmar is at least 1.75, and both its Calmar and its max drawdown beat plain GARP over the same windows.
- R19. A 6-month paper run trades forward with the same code path as the backtest. It is marked to market daily next to a plain-GARP paper book.
- R20. One-tap real-money baskets (R24) unlock only after the paper run beats plain-GARP paper on both Calmar and max drawdown.

**Execution and edge cases**

- R21. The paper simulator fills at prices it could actually have got, with slippage. A stock locked at its upper or lower circuit does not fill, an order larger than available volume fills partly, and nothing trades on exchange holidays.
- R22. When a quote is stale or missing, the allocator places no trade for that instrument and raises an alert.
- R23. When the feed or the broker is down, positions are held. After recovery there is no catch-up trading on stale state, and one outage alert goes out per outage.
- R24. In stage 2 the allocator drafts the whole rebalance as a single Dhan basket for the user to confirm. It never places an order on its own.
- R25. After a basket is confirmed, actual holdings are reconciled against intended holdings. Any mismatch raises an alert and blocks risk-increasing trades in the next rebalance until it is resolved; risk-reducing trades still go out.
- R26. Every risk path has a deterministic replay or fault-injection test, because the paper window may never trigger one: regime switch, breaker trip, hedge buy, hedge roll, circuit no-fill, stale data, and outage.
- R27. The daily regime state, each rebalance intent and each breaker trip go to the user over the existing n8n and Telegram alert path.

### Key Flows

- F1. Daily close
  - **Trigger:** market close on a trading day.
  - **Steps:** Check data freshness (R22). Compute the regime (R1). Check the breaker (R8) and position stops (R7). If the effective state changed or a stop hit, compute new target weights (R3) and the hedge (R10, R11). In paper, simulate fills at the next open (R21); in stage 2, draft the basket (R24). Alert (R27).
  - **Covered by:** R1, R3, R5, R7, R8, R10, R11, R21, R22, R24, R27
- F2. Monthly GARP rebalance
  - **Trigger:** the first trading day of the month.
  - **Steps:** Set aside the cash floor (R9). Screen GARP passers. Keep the names that meet the valuation discount (R6). Size each by its stop (R7) within the effective state's equity weight. Send what is left to the ETF-trend book (R4).
  - **Covered by:** R4, R6, R7, R9
- F3. Graduation to one-tap
  - **Trigger:** the 6-month paper run ends.
  - **Steps:** Compare against plain-GARP paper (R19). If it passes R20, enable basket drafts (R24) and reconciliation (R25). Otherwise stay on paper.
  - **Covered by:** R19, R20, R24, R25

### Acceptance Examples

- AE1. **Covers R11.** Given a ₹12L equity book and a Nifty lot notional above ₹12L, when the regime turns risk-off, no put spread is bought and the equity weight moves to the ETF-trend book.
- AE2. **Covers R8.** Given the book is down by the pre-registered breaker level from its peak while the regime still reads risk-on, when the day closes, allocation moves to risk-off weights. It stays there until the regime leaves risk-on and later re-enters it with confirmation, and the peak then resets to the book value on that day.
- AE3. **Covers R21.** Given a GARP buy for a stock locked at its upper circuit all session, the paper fill is zero. The unfilled amount stays with the ETF-trend book until the next rebalance.
- AE4. **Covers R22, R23.** Given the last quote for an ETF is from the previous session, no order for that ETF is drafted, one alert goes out, and the other instruments trade normally.
- AE5. **Covers R12.** Given an open put spread whose expiry moved because of a dated rule change, the roll happens on the new calendar, not the old one.
- AE6. **Covers R25.** Given a confirmed basket where one leg did not fill, reconciliation flags the gap and the next month's rebalance does not run until the user resolves it.
- AE7. **Covers R18, R16.** Given approach B matches approach A on the R18 bar, B is the book that moves to paper.

### Success Criteria

- The pre-registered backtest report shows, for each calendar year side by side: the allocator, plain GARP, the 50/50 blend and approach B, with CAGR, Calmar, max DD, exposure, and turnover after costs.
- Each risk path in R26 has a test that fails when that path is disabled (mutation-checked).
- After 6 months of paper trading, the user can read from the Telegram log alone why every trade happened.

### Scope Boundaries

- Deferred for later: selling premium for income (iron condors, credit spreads); auto-orders; intraday trading; capital above ₹25L and the small-cap liquidity limits that come with it; a desk UI screen. Results go out through Telegram only, and the feature pipeline's UI step is skipped for this unit.
- Not in this plan: new equity screens, new ETF-trend rules, or a standalone options book. This plan uses the existing GARP and ETF-trend rules as they are.
- Outside this product's identity: advice or baskets for anyone other than the user. A retail use case triggers the platform plan's SEBI gate (R60, R62).
- Considered and not built: per-instrument retry loops on the Dhan quote call. The next daily run already retries, and R22 makes a missed quote visible. Evidence that would change this: repeated single-instrument gaps in the paper log.
- Considered and not built: a separate risk-limit service in front of the drafter. One user, no auto-orders, and every basket is human-confirmed (R24). Evidence that would change this: any move toward auto-orders.

### Deferred to Follow-Up Work

- Live Dhan basket submission from the confirm ticket. It needs the static-IP VPS, and the Dhan basket API is UNVERIFIED on four points: leg order, mixing cash equity and F&O in one basket, T+1 crediting of sell proceeds, and DDPI for selling holdings. U9 builds the drafter and reconciliation against a fake broker. Submission ships with the execution-engine area.
- Moving the research directories onto `main`. U1 ports what it needs, and the research branches stay as they are.

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan covers the allocator and risk spine. The breakdown below is the current understanding, not a committed roadmap.

- Regime model research. This plan builds the minimal ladder (R1, R2); a richer regime model is a separate later area.
  - Can proceed independently of this plan.
- Equity book (GARP) and ETF-trend book. This plan depends on both as they stand.
  - Shares the rules frozen in R16.
- F&O book (premium income, options wizard U18/U19).
  - Enables a later income leg once an options book passes its own gate.
  - Shares `packages/data` (F&O rule calendar, bhavcopy parser).
- Execution engine (Dhan orders, static-IP VPS, confirm ticket).
  - Depends on this plan's basket drafts (R24) and reconciliation (R25). Still to decide: whether it reuses the options cockpit's confirm-ticket path.

### Dependencies / Assumptions

- `packages/data` (read-only `DhanClient`, `fno_rules`, bhavcopy `parse_csv`/`parse_zip`), `packages/quant` and `services/monitor` exist only on `refs/heads/claude/nifty-options-futures-wizard-8e56a8`. Open PR #13 adds a different `packages/data` with a holiday calendar, corporate actions, point-in-time helpers and a dated `contract_lots` engine. One `packages/data` must be on `main` first.
- The GARP screen (`research/garp/garp.py`, `bt.py`, `basket.py`) is on `refs/heads/claude/garp-screener-backtest-3fc2d0`. Asset trend, regime prior art and despiking (`research/strong-stock-backtest/sector.py`, `refine.py`, `fetch_assets.py`) are on `refs/heads/research/strong-stock-backtest`. The Kalman gate (`research/swing-screeners/swing.py`, `research/technofunda/gk.py`), the cost model (`run.py india_fees`, `simulate`) and the paper trader (`research/swing-live/live.py`, `serve.py`) are on `refs/heads/claude/upbeat-hermann-e35a41`.
- `main` already has `Action.CONFIRM_TICKET` and `human_only_reason` in `packages/core`.
- Screener restates past figures, so "as known on the trade date" (R6) is approximated by a fixed lag (KTD7). This is an assumption, not point-in-time truth.
- India VIX history availability is UNVERIFIED (KTD8).

### Outstanding Questions

**Resolve Before Planning**

- None.

**Deferred to Planning**

- None. The five planning questions were resolved in KTD6–KTD10 and the unit list.

### Sources / Research

- Gate and research history: `research/strong-stock-backtest/ATTEMPTS.md` on branch `research/strong-stock-backtest`, and the GARP results on `claude/garp-screener-backtest-3fc2d0` (commit a573ccf).
- Options pricing, F&O rule calendar and bhavcopy parser: `claude/nifty-options-futures-wizard-8e56a8` (commits 7eaa108, d7adee7). The options plan is `docs/plans/2026-11-18-1211-feat-options-wizard-plan.md` on that branch.
- Live alert path: the Dhan monitor with n8n and Telegram (commit c04888a), and `research/swing-live` on `claude/upbeat-hermann-e35a41`.
- Platform plan: `docs/plans/2026-11-12-1110-feat-axiom-desk-platform-plan.md`, covering the SEBI gate (R60, R62) and splitting backtests at rule-change dates (R110).

**Product Contract preservation:** changed R17 (window 2016–2026 → 2020-07 to 2026-11, user-approved: GARP needs FY-5 fundamentals). R8 and AE2 clarified (fresh confirmed switch releases the breaker; peak resets at release), confirmed by the user in the plan-time synthesis. R5 and F1 now name position stops (R7) in the daily check, and F1 fills at the next open. Clarified after document review, no scope change: F2 sets aside the cash floor first; R17 says R18 selects the paper book but never certifies; R25 blocks only risk-increasing trades, as confirmed in the plan-time synthesis (KTD4). The Outstanding Questions were resolved into KTDs. No other requirement changed.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **One new workspace package, `packages/allocator`, holds every rule; backtest, paper and drafter call the same functions.** R19 cannot hold while the research code reaches across worktrees with hard-coded paths, `sys.path` and `os.chdir`. Each research piece is copied in, not imported, and pinned by a parity test against its original output. Governs R19, R26.
- KTD2. **Signal at close, fill at the next session's open with slippage, in every mode.** Filling at the signal close is look-ahead, and it would make the R20 paper-vs-backtest comparison meaningless. Governs R5, R19, R21.
- KTD3. **Effective state is the more defensive of the regime and the breaker; one target and one draft per day.** It fixes the ordering when both fire on the same day and gives F2 a single equity weight to size into. Approach B has no regime: while its breaker is tripped it holds the same fixed risk-off weights as A, and it releases after a pre-registered cooldown of N trading days with the peak reset at release. B's regime-free release keeps the A-vs-B comparison (AE7) valid. Governs R1, R3, R8, R16.
- KTD4. **Risk-reducing trades go ahead during a reconciliation block or when other instruments' data is missing; risk-increasing trades wait.** Risk-reducing means sells, trims and hedge buys; risk-increasing means buys and hedge closes. De-risk orders are drafted from actual holdings, not intended ones. An instrument whose own quote is stale is never traded (R22), whichever direction. A missing regime input keeps the previous regime state. Governs R1, R8, R22, R23, R25.
- KTD5. **Hedge legs: the long put is drafted first, and the short put is conditional on the long filling in the same session. A naked short is repaired before any other order, even under a reconciliation block.** In backtest and paper both legs fill at the same open, or only the long fills. It keeps R10 true through a partial fill without a multi-day long-only phase. Governs R10, R25.
- KTD6. **Free parameters for R2: VIX threshold, breadth threshold and confirmation days, capped at three.** The Kalman length, R, Q and ATR band are inherited from the GKBN research and fixed. Every other chosen value (target weights per state, breaker level, cash floor, risk budget, stop rule, PEG ceiling, volume cap, strike and roll rules, B's volatility target and cooldown) is listed in `PREREG.md` and tagged "inherited from research, window seen" or "chosen now". The report prints the count and tags. Governs R2, R16.
- KTD7. **Point-in-time fundamentals use a fixed 60-day lag from period end, standing in for the filing date, as in `garp.py` `LAG`, with dated overrides for SEBI deadline extensions.** Availability is the later of period end plus 60 days and the extended deadline. The FY2020 (2020-07-31) and FY2021 (2021-06-30) overrides are UNVERIFIED until checked against the SEBI circulars. The lag and overrides are frozen in the pre-registration. Governs R6.
- KTD8. **India VIX history from the NSE India VIX download, committed as a dated CSV, with `^INDIAVIX` from yfinance as a cross-check.** Both sources are UNVERIFIED. If neither covers 2020-07 onward, R1 runs on two signals and the report says so; that fallback is itself pre-registered. Governs R1, R16.
- KTD9. **R14 runs on its reporting arm.** No delisted Indian stock data exists on any branch. The report states the universe is today's list and quotes the measured survivorship inflation of about 9 CAGR points from the strong-stock research. It also states that the R1 breadth signal uses the same survivor list and leans toward risk-on, and prints the share of days in each regime state per year so the paper run's mix can be compared. Governs R1, R14.
- KTD10. **The valuation discount is a PEG ceiling on the GARP passer.** PEG comes from Screener data already cached; earnings yield vs the 10-year G-sec would need a new G-sec history. The ceiling is frozen in the pre-registration. Governs R6.
- KTD11. **Lot sizes are dated per contract, never guessed, from PR #13's `contract_lots` engine.** From 2024-07-08 they are checked against the UDiFF bhavcopy row of the contract traded with `lot_mismatches`; before that, legacy rows carry no lot, so PR #13's dated entries are the source. Hedge notional per lot is the larger of lot × index level and ₹15L in every mode and every year of the window (Key Decisions). A hedge open across a lot-size change keeps its original lot. Governs R11, R12.
- KTD12. **Trading days come from PR #13's calendar and its NSE holiday file.** A missing year fails loudly rather than assuming a weekday is a trading day. The paper runner's status endpoint warns 30 days before the next year is missing, since the file ends at 2026 and the paper run reaches 2027. Governs R5, R21.
- KTD18. **`packages/data` comes from PR #13, merged first; the wizard branch then rebases onto it, bringing the read-only Dhan client and the bhavcopy parser.** The allocator uses PR #13's calendar, corporate-action adjuster and point-in-time helpers rather than writing its own. (session-settled: user-approved — chosen over merging the wizard branch first and copying a slice into the allocator: one `packages/data` and no duplicate calendar or corporate-action code.) Governs R12, R15, R21.
- KTD13. **Between monthly rebalances, an effective-state change scales existing holdings pro rata; new names enter only on the first trading day of the month.** A name that stops passing the screen is sold at the next monthly rebalance; R6 gates entry only. A blocked or missed first-of-month rebalance is skipped, with one alert, and runs normally next month. Governs R3, R5, R6, R25.
- KTD14. **The daily job is keyed by trading date in an append-only ledger.** A second run on the same date does nothing. After a missed day, state (regime, peak, breaker) is rebuilt from history with no catch-up trades. Governs R23.
- KTD15. **Staleness and spike checks look backward only.** `despike` and `run.clean` use forward medians, which are fine for cleaning history but are look-ahead in the paper path. History cleaning keeps the ported versions; the daily path gets a backward-only guard. In the paper path, a held name moving beyond the guard threshold with no matching corporate-action entry is treated as stale (R22). Governs R15, R22.
- KTD16. **Hedge premium and F&O margin come out of the equity weight, never the cash floor.** It keeps R9 a true floor. Governs R9, R11.
- KTD17. **The paper runner reuses the swing-live pattern: a local HTTP tick endpoint bound to 127.0.0.1, called by an n8n cron, with alerts forwarded to Telegram.** n8n schedules and forwards only, and Python owns all logic and alert de-duplication. That pattern is proven in `research/swing-live` and `services/monitor`. Unlike both, the key is mandatory: the server refuses to start without a non-empty monitor key. An unkeyed early tick would be final under KTD14 and corrupt the R20 evidence. Governs R19, R23, R27.

### High-Level Technical Design

Daily pipeline: one function, three callers (KTD1).

```mermaid
flowchart TB
  H[History loaders + holiday file] --> G[Backward-only guards KTD15]
  Q[Dhan quotes, paper/stage 2] --> G
  G --> R[Regime A or B]
  G --> B[Breaker + stops]
  R --> E[Effective state KTD3]
  B --> E
  E --> P[Portfolio targets: GARP, ETF trend, cash floor]
  E --> HG[Hedge: put spread, whole lots]
  P --> D[Order intents, risk-reducing first KTD4]
  HG --> D
  D --> S{Mode}
  S -->|backtest| SIM[Simulator: next-open fills]
  S -->|paper| SIM
  S -->|stage 2| BK[Basket draft + confirm ticket]
  SIM --> L[Date-keyed ledger KTD14]
  BK --> RC[Reconcile vs holdings]
  L --> AL[Alerts via n8n -> Telegram]
  RC --> AL
```

Effective state: the regime and the breaker, combined (R8, KTD3).

```mermaid
stateDiagram-v2
  [*] --> Normal
  Normal --> Tripped: book DD >= breaker level
  Tripped --> Armed: regime leaves risk-on
  Armed --> Tripped: regime stays off risk-on
  Armed --> Normal: confirmed switch into risk-on / peak := book value
  Tripped --> Tripped: regime stays risk-on
  note right of Normal: effective = regime state
  note right of Tripped: effective = risk-off weights
```

Hedge legs (R10, KTD5).

```mermaid
stateDiagram-v2
  [*] --> Flat
  Flat --> LongOnly: long filled, short did not (same open)
  Flat --> Spread: both legs filled at the same open
  LongOnly --> Spread: short filled next session
  LongOnly --> Flat: effective state leaves risk-off
  Spread --> Rolling: roll date reached and still risk-off
  Rolling --> Spread: new spread filled
  Spread --> Closing: effective state leaves risk-off (next open)
  Closing --> Flat: short bought back, then long sold
  Flat --> NakedShort: fault only
  NakedShort --> Flat: repair first, any block
```

Stage lifecycle (R19, R20, R24): `backtest-lead → paper (6 months) → graduated (drafts enabled)`. A failed graduation check stays on paper. Graduation is a recorded decision in the ledger, never a config default.

### Output Structure

```text
packages/allocator/
  pyproject.toml
  src/axiom_allocator/
    py.typed
    ports/        garp.py  trend.py  kalman.py  costs.py
    data/         history.py  calendar.py  vix.py  guards.py  fno_ref.py  fno_history.py
    regime.py  breaker.py  state.py
    portfolio.py  hedge.py
    sim.py  ledger.py
    backtest.py  report.py
    paper.py  serve.py
    basket.py  reconcile.py
  tests/
    test_*.py  (one per module)
    parity/   fixtures captured from the research branches
    replay/   scenario files for R26
research/regime-allocator/
  PREREG.md  README.md  (results)
```

### Assumptions

- The research parity fixtures can be regenerated from the cached Screener pages and yfinance data on the research branches. If a cache is missing, the fixture is captured from that branch's committed output instead.
- The swing-live HTTP and n8n pattern carries over unchanged to a daily cadence.

---

## Implementation Units

| U-ID | Title | Key files | Depends on |
|---|---|---|---|
| U1 | Package scaffold and parity ports | `packages/allocator/src/axiom_allocator/ports/*` | merge gate |
| U2 | Data, calendar, lots and guards | `data/*` | U1 |
| U3 | Regime, breaker and effective state | `regime.py`, `breaker.py`, `state.py` | U2 |
| U4 | Portfolio construction | `portfolio.py` | U3 |
| U5 | Hedge | `hedge.py` | U2, U3 |
| U6 | Simulator and ledger | `sim.py`, `ledger.py` | U4, U5 |
| U7 | Pre-registration, backtest and report | `backtest.py`, `report.py`, `research/regime-allocator/*` | U6 |
| U8 | Paper runner and alerts | `paper.py`, `serve.py` | U6 |
| U9 | Graduation, basket drafts, reconciliation | `basket.py`, `reconcile.py` | U8 |
| U10 | Risk-path replay suite | `tests/replay/*` | U6, U8, U9 |

### U1. Package scaffold and parity ports

- **Goal:** one importable, typed package holding the research rules, each pinned to its original numbers.
- **Requirements:** R13, R15, R19; KTD1.
- **Dependencies:** the `packages/data` merge gate (Open Questions).
- **Files:** `packages/allocator/pyproject.toml`, `packages/allocator/src/axiom_allocator/ports/{garp,trend,kalman,costs}.py`, `pyproject.toml` (root: dependency, uv source, workspace member), `packages/allocator/tests/test_ports_parity.py`, `packages/allocator/tests/parity/*`.
- **Approach:**
  1. Scaffold like `packages/data` on the wizard branch: hatchling, `src/axiom_allocator`, `py.typed`, `tests/`.
  2. Port `garp.py` `screen_row`/`screen_panel`/`split_adjust`, `sector.py` `trend_weights`/`breadth`, `swing.py` `kalman` with `gk.py` `kal_lines`/`half_atr`, `run.py` `india_fees`, `clean` and slippage, and `fetch_assets.py` `despike`.
  5. Commit the parity fixtures. The Screener HTML cache is git-ignored and lives only in the `garp-screener-backtest-3fc2d0` worktree, so copy it to a durable local path before that worktree is removed; a re-fetch returns restated figures.
  3. Remove every hard-coded path, `sys.path` and `os.chdir`. Callers pass data in.
  4. Add F&O costs (STT on sell premium, exchange, stamp) beside `india_fees`. Rates are UNVERIFIED and marked in code as such.
- **Execution note:** capture parity fixtures from each research branch first, then port until they match.
- **Patterns to follow:** `packages/data` layout and strict pyright on the wizard branch; `research/garp/test_garp.py` for screen fixtures.
- **Test scenarios:**
  - GARP screen on a captured 2021-01 panel returns the same passer set as `research/garp`.
  - `trend_weights` on captured asset closes returns the research weights to 1e-9.
  - Banded Kalman lines on Nifty 2020–2023 match `gk.py` output to 1e-9.
  - `india_fees` for a ₹1L delivery buy and sell matches `run.py`.
  - `despike` removes the Dec 2019 -90%/+899% ETF artefact as `fetch_assets.py` does.
  - F&O cost on one Nifty put spread round trip equals the hand-computed fee sum.
- **Verification:** parity tests pass; `pyright` and `ruff` are clean over the new package; no file in it references another worktree.

### U2. Data, calendar, lots and guards

- **Goal:** every input the rules need, with trading days, lot sizes and freshness checked before use.
- **Requirements:** R1, R11, R12, R15, R22; KTD8, KTD11, KTD12, KTD15.
- **Dependencies:** U1.
- **Files:** `data/{history,calendar,vix,guards,fno_ref,fno_history}.py`, `tests/test_calendar.py`, `tests/test_guards.py`, `tests/test_fno_ref.py`, `tests/test_vix.py`.
- **Approach:**
  1. History loaders read the Screener cache, yfinance and AMFI into one adjusted price panel (R15).
  2. `calendar` wraps PR #13's calendar (KTD12). A date in a year with no entries raises.
  3. `vix` loads the committed NSE CSV, cross-checks yfinance where available, and reports coverage (KTD8).
  4. `fno_ref` reads lot sizes per KTD11 and expiry weekday changes from `fno_rules`.
  5. An F&O history loader downloads NSE F&O bhavcopy files from 2020-07 onward, keeps only NIFTY index-option rows in a dated local cache, and reports date coverage. The NSE archive URL pattern is UNVERIFIED.
  6. A corporate-action calendar for the paper path, loaded before each tick through PR #13's corporate-action adjuster (KTD18).
  7. `guards` flags a quote as stale if it is older than the last trading session, and flags a spike from past data only (KTD15).
- **Patterns to follow:** `packages/data` `parse_csv`/`parse_zip`/`lot_mismatches`; `live.py` `parse_quotes`.
- **Test scenarios:**
  - 2025-10-02 (holiday) is not a trading day; 2025-10-03 is.
  - A date in a year missing from the holiday file raises, never defaults.
  - Nifty contract rows before and after a lot-size change return their own lot sizes, for one change before 2024-07-08 (from the dated table) and one after (from UDiFF rows).
  - `lot_mismatches` returns no NIFTY rows over the UDiFF overlap.
  - F&O loader reports coverage gaps by date range; a session with no NIFTY option rows is listed.
  - An expiry under the post-2025-09-01 Tuesday rule resolves to Tuesday; a pre-rule contract keeps Thursday.
  - Quote timestamped the previous session → stale; same session → fresh.
  - Spike check on a series with a future spike does not flag today (no look-ahead).
  - VIX loader reports coverage gaps by date range.
- **Verification:** tests pass; VIX coverage printed for 2020-07 onward (NOT RUN until data sourced).

### U3. Regime, breaker and effective state

- **Goal:** one daily effective state from regime A (or B) and the breaker.
- **Requirements:** R1, R2, R8, R16; KTD3, KTD6. Covers AE2, AE7.
- **Dependencies:** U2.
- **Files:** `regime.py`, `breaker.py`, `state.py`, `tests/test_regime.py`, `tests/test_breaker.py`, `tests/test_state.py`.
- **Approach:**
  1. Regime A labels each close from the banded Kalman trend, VIX and breadth, with a confirmation-days rule. Parameters come from one frozen config object, and loading it counts the free parameters against R2.
  2. Approach B ignores signals: volatility-target weights plus a breaker with the same trip level, fixed risk-off weights while tripped, and a cooldown release (KTD3).
  3. The breaker follows the state diagram: trip, armed after the regime leaves risk-on, release on a confirmed switch into risk-on, and the peak resets at release.
  4. `state` returns the more defensive of regime and breaker (KTD3).
- **Execution note:** test-first; the breaker state machine is where money is lost.
- **Test scenarios:**
  - A config with 4 free regime parameters is rejected.
  - Approach B trips, holds risk-off weights for exactly N trading days, releases, and resets its peak; no regime label is read.
  - Covers AE2. Trip while risk-on, 3 more risk-on days → still tripped; regime goes caution, then risk-on confirmed → released, peak equals book value that day.
  - Tripped, regime flickers into risk-on for fewer days than confirmation → stays tripped.
  - Regime risk-on, breaker tripped same day → effective risk-off.
  - Regime risk-off, breaker normal → effective risk-off.
  - VIX missing for a day → regime keeps the previous state (KTD4), no switch.
  - Two-signal mode (VIX unavailable) produces labels and records the mode.
- **Verification:** tests pass; mutation (drop the peak reset, drop confirmation) makes a named test fail.

### U4. Portfolio construction

- **Goal:** target holdings for GARP, ETF trend and cash from the effective state.
- **Requirements:** R3, R4, R5, R6, R7, R9; KTD7, KTD10, KTD13, KTD16. Covers F2, AE1.
- **Dependencies:** U3.
- **Files:** `portfolio.py`, `tests/test_portfolio.py`.
- **Approach:**
  1. On the first trading day of the month: screen, apply the PEG ceiling with the 60-day lag, size each name so its stop loss equals the risk budget, cap at the state's equity weight.
  2. Leftover equity capital goes to ETF trend; ETF-trend capital with all assets below SMA200 goes to the liquid ETF.
  3. The cash floor comes off the top. Hedge premium is taken from the equity weight.
  4. Mid-month state changes scale holdings pro rata with no new names; names failing the screen are sold at the next monthly rebalance.
  5. Stops are checked daily at close; a hit exits at the next open.
- **Test scenarios:**
  - Fundamentals with period end 59 days before the rebalance are not used; 61 days → used.
  - FY2020 annual data is not used on 2020-07-01 (deadline override).
  - A passer above the PEG ceiling is not bought; a held name later above it is kept.
  - Stop 10% below entry, risk budget 0.5% of a ₹20L book → position ₹1L.
  - Only 3 names pass → the rest of the equity weight is in ETF trend, cash floor intact.
  - All ETF-trend assets below SMA200 → that capital is in the liquid ETF.
  - Mid-month caution → each GARP holding scaled by the same factor; no new name added.
  - Covers AE1. ₹12L equity book, lot notional above that → no hedge target, equity weight moves to ETF trend.
  - Hedge premium never reduces cash below the floor.
- **Verification:** tests pass; weights always sum to 1 within 1e-9 (assert in tests).

### U5. Hedge

- **Goal:** choose, size, roll and close Nifty put spreads by the hedge state diagram.
- **Requirements:** R10, R11, R12; KTD5, KTD11, KTD16. Covers AE1, AE5.
- **Dependencies:** U2, U3.
- **Files:** `hedge.py`, `tests/test_hedge.py`.
- **Approach:**
  1. In effective risk-off, pick strikes and expiry by pre-registered rules from bhavcopy rows (EOD settle prices in backtest; quotes in paper).
  2. Size in whole lots up to equity exposure; zero lots if one lot is too big (R11).
  3. Emit legs in order: long first, short conditional on the long filling in the same session (KTD5).
  4. Roll on the dated calendar before expiry while still risk-off. When the effective state leaves risk-off, close at the next open (short first, then long). Trim whole lots when exposure falls below hedge notional.
- **Execution note:** test-first.
- **Test scenarios:**
  - Risk-off, ₹20L equity → 1 lot; ₹12L equity → 0 lots.
  - A 2021 contract with lot × index of ₹8L is still sized as ₹15L notional (floor applies to every year).
  - Report counts hedge-active days per year.
  - Both legs drafted for the same open; the short fills only if the long fills.
  - Long fill rejected → short not filled; the short is redrafted only after a long fill is recorded.
  - Short filled with no long (injected fault) → repair order drafted first, ahead of all others.
  - Covers AE5. Contract whose expiry moved under a rule change rolls on the new date.
  - Effective state leaves risk-off before the roll date → spread closed at the next open, short first.
  - Lot size changes while open → the open spread keeps its original lot.
- **Verification:** tests pass; no code path emits a short leg without a long fill (mutation-checked).

### U6. Simulator and ledger

- **Goal:** realistic fills and one date-keyed record shared by backtest and paper.
- **Requirements:** R13, R15, R21, R23; KTD2, KTD4, KTD14. Covers AE3.
- **Dependencies:** U4, U5.
- **Files:** `sim.py`, `ledger.py`, `tests/test_sim.py`, `tests/test_ledger.py`.
- **Approach:**
  1. Fill intents at the next session's open with slippage, as `simulate()` does in research.
  2. A stock locked at its circuit fills zero; fills cap at the pre-registered share of the volume traded.
  3. Charge `india_fees` and F&O costs on every fill.
  4. Adjust quantity, stop and cost basis on corporate-action ex-dates, using PR #13's adjuster.
  5. Order risk-reducing intents before risk-increasing ones (KTD4).
  6. The ledger is append-only and keyed by trading date; a second write for a date is a no-op.
- **Test scenarios:**
  - Covers AE3. Upper-circuit-locked buy → zero fill, cash stays with ETF trend.
  - Order size 3x the volume cap → partial fill at the cap.
  - Signal on Friday close, Monday holiday → fills Tuesday open.
  - 1:2 split on a held name → quantity doubles, stop halves, no stop triggered, book value unchanged.
  - Running the same date twice leaves the ledger unchanged.
  - After a missed day, state rebuild produces no trades for the missed date.
  - Fees on a round trip equal the `india_fees` parity value.
- **Verification:** tests pass.

### U7. Pre-registration, backtest and report

- **Goal:** one frozen run over 2020-07 to 2026-11 with every comparison book, reported per calendar year.
- **Requirements:** R14, R16, R17, R18; KTD6–KTD10. Covers AE7, Success Criteria 1.
- **Dependencies:** U6.
- **Files:** `backtest.py`, `report.py`, `research/regime-allocator/PREREG.md`, `research/regime-allocator/README.md`, `tests/test_backtest.py`, `tests/test_report.py`.
- **Approach:**
  1. `PREREG.md` lists every parameter value with its provenance tag (KTD6), universe, cost rates, VIX mode, PIT lag overrides (KTD7), the comparison books (plain GARP, 50/50, approach B), and the R18 bar. It is committed alone and approved by the user before any real-data run.
  2. `backtest.py` replays the daily pipeline over history through U6, refusing to run without a pre-registration hash.
  3. `report.py` writes the per-year table, survivorship and breadth disclosure (KTD9), the parameter count and provenance tags (KTD6), and the A-vs-B verdict (AE7). Per year it also prints days in each regime state, days tripped, and hedge-active days with hedge P&L.
- **Execution note:** run the real-data backtest once only, after the pre-registration commit. Commit a negative result only with the user's explicit OK, per the backtest commit gate.
- **Test scenarios:**
  - `backtest.py` without a pre-registration hash refuses to run.
  - A changed parameter after pre-registration fails the hash check.
  - On a synthetic two-year fixture, the per-year table has one row per year per book.
  - Covers AE7. B equals A on the R18 bar → report selects B.
  - Report always includes survivorship and data-snooping disclosures.
  - R18: CAGR 25%, Calmar 1.9 but DD worse than GARP → FAIL.
- **Verification:** tests pass; real-data run NOT RUN inside this PR's checks.

### U8. Paper runner and alerts

- **Goal:** the same daily pipeline running forward on live quotes, with Telegram alerts.
- **Requirements:** R19, R22, R23, R27; KTD14, KTD17. Covers AE4.
- **Dependencies:** U6.
- **Files:** `paper.py`, `serve.py`, `research/regime-allocator/n8n-workflow.json`, `tests/test_paper.py`, `tests/test_serve.py`.
- **Approach:**
  1. `serve.py` binds 127.0.0.1 and exposes a daily tick and a status endpoint, as in `research/swing-live/serve.py`. It refuses to start unless the monitor key is set and non-empty (KTD17), and every endpoint, status included, checks the key header with a constant-time compare.
  2. The tick pulls Dhan quotes through `DhanClient`, runs the pipeline, writes the ledger, and returns new alerts.
  3. A plain-GARP paper book runs beside it in the same tick (R19).
  4. Alerts are de-duplicated in Python; n8n only schedules and forwards. One outage alert per outage.
  5. Secrets come only from the user's environment.
- **Patterns to follow:** `research/swing-live/{live,serve}.py`; the `services/monitor` fakeable `DataSource` protocol.
- **Test scenarios:**
  - Covers AE4. One ETF quote stale → no intent for it, one alert, others trade.
  - Feed down for three ticks → one outage alert, positions held, no trades.
  - Feed back → no catch-up trades for the missed days.
  - Request without the key header → rejected.
  - Server started without the monitor key exits with an error and binds no port.
  - 1:1 bonus ex-date on a held name, from the corporate-action calendar → no stop exit, book value unchanged.
  - Held name drops 50% with no calendar entry → treated as stale: no trade, one alert.
  - Same tick date called twice → second call returns no new alerts and no trades.
  - Plain-GARP shadow book updates on every tick.
- **Verification:** tests pass with a fake `DataSource`; the live tick against Dhan is NOT RUN in CI.

### U9. Graduation, basket drafts, reconciliation

- **Goal:** after graduation, drafts the user confirms, and checks of what actually happened.
- **Requirements:** R20, R24, R25; KTD4, KTD5, KTD13. Covers F3, AE6.
- **Dependencies:** U8.
- **Files:** `basket.py`, `reconcile.py`, `tests/test_basket.py`, `tests/test_reconcile.py`.
- **Approach:**
  1. Graduation compares paper vs plain-GARP paper on Calmar and max DD and records the decision in the ledger. Drafts stay disabled until that record exists.
  2. A draft is a basket document plus a `CONFIRM_TICKET` action from `packages/core`, valid for one session. Sells come before buys, and buys are sized to cash the broker reports.
  3. Reconciliation compares broker holdings (fake broker in tests) with intended holdings. A mismatch blocks risk-increasing drafts only; de-risk drafts still go out, from actual holdings.
  4. Nothing in this unit calls a Dhan order endpoint.
- **Test scenarios:**
  - Before a graduation record → no draft produced.
  - Paper beats GARP on Calmar but not DD → not graduated.
  - A draft older than one session is refused on confirm.
  - Covers AE6. One leg unfilled → mismatch alert, next monthly rebalance blocked.
  - Blocked, then breaker trips → de-risk draft still produced from actual holdings.
  - A draft never contains a short put without the matching long already held.
  - Grep-level test: the package contains no Dhan order or basket endpoint call.
- **Verification:** tests pass.

### U10. Risk-path replay suite

- **Goal:** each R26 risk path proven by a deterministic replay, since the paper window may never trigger it.
- **Requirements:** R26; Success Criteria 2.
- **Dependencies:** U6, U8, U9.
- **Files:** `tests/replay/scenarios/*.yaml`, `tests/replay/test_replay.py`.
- **Approach:** each scenario is a short dated market tape plus injected faults, replayed through the full daily pipeline. The test enumerates the R26 paths from one list in the suite and asserts every listed path has at least one scenario.
- **Test scenarios:**
  - Regime switch risk-on → risk-off: equity trimmed, hedge drafted next open.
  - Breaker trip and release per AE2.
  - Hedge buy, then roll across a rule-change expiry.
  - Circuit no-fill on a GARP buy.
  - Stale quote on the breaker-trip day: book valued on last good prices, breaker still trips.
  - Feed outage across a month start: that month's rebalance skipped with one alert, next month runs normally.
  - Coverage check: every path in the R26 list has a scenario.
- **Verification:** suite passes; disabling each guarded branch makes its scenario fail (mutation run recorded in the PR).

---

## Verification Contract

| Gate | Command | Applies to |
|---|---|---|
| Lint | `uv run ruff check .` and `uv run ruff format --check .` | all units |
| Types | `uv run pyright` | all units |
| Tests | `uv run pytest packages/allocator` then `uv run pytest` | all units |
| Lockfile | `uv sync --locked --python 3.12` | U1 |
| Mutation | break the guarded line, show the named test fails, restore | U3, U5, U10 |
| Real-data backtest | `backtest.py` against the pre-registration | U7, after the user approves the pre-registration; NOT RUN in CI |

No suppressions (`type: ignore`, `noqa`), per the global rules.

---

## Definition of Done

- U1–U10 merged in one PR with CI green.
- Every parity test passes against fixtures captured from the research branches.
- Each R26 path has a replay scenario, and the mutation runs are recorded in the PR description.
- `PREREG.md` is committed and approved by the user before any real-data run.
- No code path places an order; U9's grep test passes.
- `ponytail:ponytail-review` has run on the full diff, and each finding is fixed or explicitly rejected.
- Dead-end and experimental code from abandoned attempts is removed from the diff.
- Not in this Definition of Done: the 6-month paper run (R19), graduation (R20), and live Dhan submission (Deferred to Follow-Up Work).

---

## Open Questions

- **Merge gate (blocks U1):** merge PR #13 (`feat/u5-instruments-calendar-fno-rules`) to `main`, then rebase `refs/heads/claude/nifty-options-futures-wizard-8e56a8` onto it and merge (KTD18). Each merge needs its own review and the user's go-ahead. U1–U10 need only `packages/data`; `packages/quant` is not used.
- **Hedge idle at this capital (accepted, not blocking):** with the ₹15L floor (KTD11), the hedge will rarely fire at ₹10–25L. The report's hedge-active day count makes this visible.
- **Graduation noise (risk, not blocking):** if the 6-month paper window holds no real drawdown, the R20 comparison is noise. The report shows both books' drawdowns so the user can judge.
- **Pre-registration values (gate on U7's real-data run):** the user approves the parameter values, cost rates and VIX mode in `PREREG.md`.
- **Deferred to implementation:** the exact F&O fee rates and whether yfinance `^INDIAVIX` covers 2020-07 onward (UNVERIFIED).
