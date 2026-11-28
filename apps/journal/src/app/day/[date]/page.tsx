"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { HitsTable, IntradayTable, TradesTable, WhyFired } from "@/components/bits";
import { Reveal } from "@/components/reveal";
import { PageHead } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { type Day, type DayRow, type Meta, type Stats, useApi, useHref, useMode } from "@/lib/api";
import { stepWeekday } from "@/lib/fmt";

export default function DayJournal() {
  const mode = useMode();
  const href = useHref();
  const param = useParams<{ date: string }>().date;
  const meta = useApi<Meta>("/meta");
  const days = useApi<DayRow[]>(`/days?mode=${mode}`);
  // "latest": the last session with hits, or the last exit date while the signals file is not written yet.
  const stats = useApi<Stats>(param === "latest" ? `/stats?mode=${mode}` : null);
  const date = param !== "latest" ? param : (meta.data?.last ?? stats.data?.equity.at(-1)?.exit_date ?? null);
  const valid = !date || /^\d{4}-\d{2}-\d{2}$/.test(date);
  const day = useApi<Day>(date && valid ? `/day/${date}?mode=${mode}` : null);

  // Sessions (hits, fills or exits) step in the list, ascending; nothing past either end.
  // Only an empty or unreadable session list falls back to weekdays; a holiday just shows an empty day.
  const list = days.data ?? [];
  const weekdays = !days.loading && !list.length;
  const at = date && valid && !days.loading ? date : null;
  const prev = at ? (weekdays ? stepWeekday(at, -1) : list.filter((x) => x.date < at).at(-1)?.date) : undefined;
  const next = at ? (weekdays ? stepWeekday(at, 1) : list.find((x) => x.date > at)?.date) : undefined;
  const d = day.data;
  const rules = new Map(meta.data?.screeners.map((s) => [s.name, s]));
  const screenersIn = [...new Set(d?.entered.map((t) => t.screener))];

  return (
    <>
      <PageHead title={date && valid ? `Day journal ${date}` : "Day journal"}>
        One session of the backtest in exit mode <span className="num text-ink">{mode}</span>: what was flagged, what filled and why, what closed and why, and what was still held.
      </PageHead>

      <div className="mb-8 flex flex-wrap items-center gap-3">
        {prev ? <Button asChild><Link href={href(`/day/${prev}`)}>← {prev}</Link></Button> : <Button disabled>← Prev</Button>}
        {next ? <Button asChild><Link href={href(`/day/${next}`)}>{next} →</Link></Button> : <Button disabled>Next →</Button>}
        {date && valid && <Link className="link" href={href("/screener", { date })}>Open in screener</Link>}
      </div>

      {!valid && <ErrorState error={`"${date}" is not a date. Use /day/YYYY-MM-DD.`} />}
      {(day.error || stats.error) && <ErrorState error={day.error ?? stats.error ?? ""} />}
      {(day.loading || (param === "latest" && !date && (stats.loading || meta.loading))) && <Skeleton rows={10} />}
      {param === "latest" && !date && stats.data && (
        <Empty title="No session to show.">Neither backtest_signals.csv nor backtest_trades.csv has rows. Run <Cmd>uv run python backtest.py</Cmd> in services/eod-bot.</Empty>
      )}

      {d && (
        <>
          <Reveal i={0}>
            <Section n="01" title="Screener hits" note={`${d.hits.length} flagged at the close`}>
              {d.hits.length ? <HitsTable hits={d.hits} mode={mode} label={`Screener hits on ${d.date}`} showScreener /> : (
                <Empty title={`No screener hit recorded for ${d.date}.`}>
                  {meta.data?.files.hits === null ? <>backtest_signals.csv is not on file: run <Cmd>uv run python backtest.py</Cmd>.</> : "No screener fired on this session, or it was not a trading day."}
                </Empty>
              )}
            </Section>
          </Reveal>
          <Reveal i={1}>
            <Section n="02" title="Entered" note={`${d.entered.length} simulated fills`}>
              {d.entered.length ? (
                <>
                  <TradesTable trades={d.entered} label={`Trades entered on ${d.date}`} />
                  <div className="mt-3 grid gap-3 lg:grid-cols-2">
                    {screenersIn.map((s) => (
                      <div key={s} className="rounded-2 border border-hairline p-3">
                        <p className="label mb-2 text-ink-dim">Entry reason · {s} · values of {d.entered.find((t) => t.screener === s)?.symbol}</p>
                        <WhyFired screener={rules.get(s)} row={d.entered.find((t) => t.screener === s) ?? {}} />
                      </div>
                    ))}
                  </div>
                </>
              ) : <Empty title="Nothing filled on this session." />}
            </Section>
          </Reveal>
          <Reveal i={2}>
            <Section n="03" title="Exited" note={`${d.exited.length} closed`}>
              {d.exited.length ? <TradesTable trades={d.exited} label={`Trades exited on ${d.date}`} /> : <Empty title="Nothing closed on this session." />}
            </Section>
          </Reveal>
          <Reveal i={3}>
            <Section n="04" title="Holding" note={`${d.holding.length} carried through the session`}>
              {d.holding.length ? <TradesTable trades={d.holding} label={`Positions held through ${d.date}`} /> : <Empty title="No position was carried through this session." />}
            </Section>
          </Reveal>
          <Reveal i={4}>
            <Section n="05" title="15-minute strong start" note="stop = low of the first 15m candle">
              {d.intraday.length ? <IntradayTable rows={d.intraday} label={`15-minute strong-start tests on ${d.date}`} /> : (
                <Empty title="No 15-minute test row for this session.">intraday_trades.csv has no row dated {d.date}.</Empty>
              )}
            </Section>
          </Reveal>
        </>
      )}
    </>
  );
}
