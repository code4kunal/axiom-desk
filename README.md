# Axiom Desk

Research, charting, options and hedging platform for the Indian market, built agent-native: every capability is reachable from its screen, the command bar and the agent through one registry.

The plan is `docs/plans/2026-11-12-1110-feat-axiom-desk-platform-plan.md`.

## Layout

- `packages/<name>/src/<module>`: Python packages (uv workspace). Every number is computed here.
- `apps/desk`: the desk app (Next.js, pnpm workspace).
- `services/`: API, workers, stream gateway, sandbox.
- `tools/`: benchmarks, hooks and repo checks.
- `research/`: pre-registered studies and paper forward tests (swing screeners, swing-live, GARP, accumulation, strong-stock).

## Trading agent: one codebase

Everything the trading agent runs lives here; nothing runs from scratch folders or side branches.

| Book | Where | Run |
|---|---|---|
| Options swing desk (NSE index + stock options, paper) | `packages/options` (`axiom_options.swing`), `services/monitor` | `uv run axiom-swing scan` (`services/monitor/SWING.md`) |
| Options live monitor (positions, greeks, guards) | `services/monitor` | `uv run axiom-monitor` |
| Equity EOD swing screener, strong-start entries, regime, FX alerts | `services/eod-bot` | `cd services/eod-bot && uv run python bot.py screen` (`services/eod-bot/README.md`) |
| Swing books paper forward test (n8n) | `research/swing-live` | `research/swing-live/README.md` |
| GARP monthly paper basket | `research/garp`, `research/garp-paper` | `research/garp-paper/monthly.sh` |

Market data: `axiom_data.vendors.dhan` (read-only). Orders: only `services/eod-bot/dhan_io.py`, paper unless `DHAN_LIVE=1` and `--live`.
Secrets only from the environment (`DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, ...).

## Commands

```bash
uv sync --python 3.12 --all-packages --group research
uv run ruff check . && uv run pyright && uv run pytest
pnpm install && pnpm -r typecheck && pnpm -r lint && pnpm -r test
git config core.hooksPath tools/hooks   # secret scan before each commit
for d in research/*/ services/eod-bot/; do (cd $d && uv run --group research pytest -q); done  # flat-module suites
```
