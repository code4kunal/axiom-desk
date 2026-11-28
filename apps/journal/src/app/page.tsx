"use client";
import { useMemo, useState } from "react";
import { R, Telemetry } from "@/components/bits";
import { EquityChart } from "@/components/chart";
import { Reveal } from "@/components/reveal";
import { PageHead } from "@/components/shell";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { Table, Td, Th } from "@/components/ui/table";
import { ToggleGroup, ToggleItem } from "@/components/ui/toggle-group";
import { type Book, type Meta, type Stats, useApi, useMode } from "@/lib/api";
import { fmtNum, fmtPct } from "@/lib/fmt";

export default function Ledger() {
  const mode = useMode();
  const stats = useApi<Stats>(`/stats?mode=${mode}`);
  const meta = useApi<Meta>("/meta");
  const eq = stats.data?.equity;
  const [bookName, setBookName] = useState<string>();
  const [slots, setSlots] = useState("5");
  const book = useApi<Book>(`/book?slots=${slots}${bookName ? `&name=${encodeURIComponent(bookName)}` : ""}`);

  const all = stats.data?.all?.[0];
  const exits = useMemo(() => [...(stats.data?.exits ?? [])].sort((a, b) => b.n - a.n), [stats.data]);
  const closed = exits.reduce((s, e) => s + e.n, 0);
  const rule = meta.data?.playbook?.rule;

  return (
    <>
      <PageHead title="Ledger">
        Simulated results of the swing-momentum backtest in exit mode <span className="num text-ink">{mode}</span>. R is net of the{" "}
        <span className="num text-ink">{fmtPct(meta.data?.cost_round_trip, 2)}</span> round-trip cost. Nothing here is a live trade.
      </PageHead>

      {stats.error && <ErrorState error={stats.error} />}
      {stats.loading && <Skeleton rows={8} />}
      {stats.data && !eq?.length && (
        <Empty title={`No closed trades in mode ${mode}.`}>
          backtest_trades.csv is missing or has no rows for this mode. Run <Cmd>uv run python backtest.py</Cmd> in services/eod-bot.
        </Empty>
      )}

      {eq && eq.length > 0 && (
        <>
          <Reveal i={0}>
            <Section n="01" title="Account equity" note="1% risk per trade, sized and slot-limited, against the Nifty">
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <label className="label text-ink-dim" htmlFor="book">Book</label>
                <select id="book" className="h-8 max-w-full rounded-2 border border-hairline bg-ground px-2 text-small text-ink" value={book.data?.name ?? ""} onChange={(e) => setBookName(e.target.value)}>
                  {(book.data?.books ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
                </select>
                <ToggleGroup type="single" value={slots} onValueChange={(v) => v && setSlots(v)} aria-label="Open positions at most">
                  {["5", "10"].map((n) => <ToggleItem key={n} value={n}>{n} slots</ToggleItem>)}
                </ToggleGroup>
              </div>
              {book.error && <ErrorState error={book.error} />}
              {book.data && book.data.curve.length > 1 && (
                <>
                  <div className="rounded-2 border border-hairline">
                    <EquityChart unit="index" equity={book.data.curve} nifty={book.data.nifty} label={`Account equity of book ${book.data.name}, ${fmtNum((book.data.cagr ?? 0) * 100, 1)}% a year against the Nifty's ${fmtNum((book.data.nifty_cagr ?? 0) * 100, 1)}%`} />
                  </div>
                  <p className="mt-2 text-caption text-ink-dim">
                    <span className="num">━</span> book, <span className="num">┄</span> Nifty 50, both 100 on {book.data.start}. At most {book.data.slots} positions, one per symbol;{" "}
                    {fmtNum(book.data.skipped, 0)} of {fmtNum(book.data.signals, 0)} signals skipped while full. Books were fixed before the run (strategies.py).
                  </p>
                  <div className="mt-4">
                    <Telemetry
                      items={[
                        ["book CAGR", <R key="c" value={(book.data.cagr ?? 0) * 100} unit="%" />],
                        ["Nifty CAGR", <R key="n" value={(book.data.nifty_cagr ?? 0) * 100} unit="%" />],
                        ["2x Nifty bar", (book.data.cagr ?? 0) >= 2 * (book.data.nifty_cagr ?? Infinity) ? "met" : "not met"],
                        ["max drawdown, at least", fmtPct(book.data.max_dd)],
                        ["trades taken", fmtNum(book.data.trades, 0)],
                      ]}
                    />
                  </div>
                </>
              )}
              {book.data && book.data.curve.length <= 1 && <Empty title="This book took no trades.">No signal passed its filters in backtest_trades.csv.</Empty>}
            </Section>
          </Reveal>

          <Reveal i={1}>
            <Section n="02" title="Every signal" note={`mode ${mode}: each signal traded alone, overlapping, unsized`}>
              <p className="mb-3 max-w-prose text-small text-ink-dim">
                These are per-signal results for finding what works. Their R sum is not an account: many signals fire on the same day, and no account could hold them all.
              </p>
              {all && (
                <div className="mt-4">
                  <Telemetry
                    items={[
                      ["closed trades", fmtNum(all.trades, 0)],
                      ["open at end", String(stats.data?.open ?? 0)],
                      ["win rate", `${fmtNum(all.win_pct, 1)}%`],
                      ["mean net R", <R key="m" value={all.mean_r} />],
                      ["total net R", <R key="t" value={all.total_r} />],
                      ["avg hold, sessions", fmtNum(all.avg_hold, 1)],
                    ]}
                  />
                </div>
              )}
            </Section>
          </Reveal>

          <Reveal i={2}>
            <Section n="03" title="Exit reasons" note="are we exiting too early? read mean R against count">
              <Table aria-label="Exit reasons">
                <thead>
                  <tr><Th>Exit reason</Th><Th num>Mean net R</Th><Th num>Trades</Th><Th num>Sum net R</Th><Th num>Share</Th><Th>Share of closed</Th></tr>
                </thead>
                <tbody>
                  {exits.map((e) => (
                    <tr key={e.why}>
                      <Td className="font-medium">{e.why}</Td>
                      <Td num><R value={e.mean_r} /></Td>
                      <Td num>{e.n}</Td>
                      <Td num><R value={e.mean_r * e.n} /></Td>
                      <Td num>{fmtPct(e.n / closed, 1)}</Td>
                      <Td className="min-w-32"><span className="block h-2 bg-ink" style={{ width: `${(e.n / closed) * 100}%` }} /></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              {exits.some((e) => e.why.includes("(derived)")) && (
                <p className="mt-2 text-caption text-ink-dim">
                  “(derived)” reasons are inferred from R because this trades file predates the <span className="num">why</span> column. Rerun <Cmd>backtest.py</Cmd> for recorded exit reasons.
                </p>
              )}
            </Section>
          </Reveal>

          <Reveal i={3}>
            <Section n="04" title="By screener" note="closed trades only">
              <Table aria-label="Results by screener">
                <thead>
                  <tr><Th>Screener</Th><Th num>Trades</Th><Th num>Win rate</Th><Th num>Mean net R</Th><Th num>Total net R</Th><Th num>Avg hold</Th></tr>
                </thead>
                <tbody>
                  {stats.data?.by_screener.map((s) => (
                    <tr key={s.screener}>
                      <Td className="font-medium">{s.screener}</Td>
                      <Td num>{s.trades}</Td>
                      <Td num>{fmtNum(s.win_pct, 1)}%</Td>
                      <Td num><R value={s.mean_r} /></Td>
                      <Td num><R value={s.total_r} /></Td>
                      <Td num>{fmtNum(s.avg_hold, 1)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Section>
          </Reveal>

          <Reveal i={4}>
            <Section n="05" title="Playbook rule" note={meta.data?.playbook?.asof ? `learned as of ${meta.data.playbook.asof}` : undefined}>
              {rule ? (
                <Telemetry
                  items={[
                    ...Object.entries(rule).map(([k, v]): [string, string] => [k, String(v)]),
                    ["train lower bound, R", fmtNum(meta.data?.playbook?.train_lcb, 3)],
                  ]}
                />
              ) : (
                <Empty title="No playbook on file.">playbook.json is written by <Cmd>uv run python learn.py</Cmd> in services/eod-bot.</Empty>
              )}
            </Section>
          </Reveal>

        </>
      )}
    </>
  );
}
