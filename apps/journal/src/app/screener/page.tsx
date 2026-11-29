"use client";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { HitsTable } from "@/components/bits";
import { HitPanel } from "@/components/hit-panel";
import { PageHead } from "@/components/shell";
import { Top10Section } from "@/components/top10";
import { Button } from "@/components/ui/button";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { type Day, type DayRow, type Hit, type Meta, useApi, useHref, useMode, useSetQuery } from "@/lib/api";
import { cn } from "@/lib/cn";

// Hit count carried by lightness on one hue (DESIGN §8.2 ramp); the count is always printed in the cell.
const HEAT = ["bg-heat-1 text-ink", "bg-heat-2 text-ink", "bg-heat-3 text-ink", "bg-heat-4 text-ground", "bg-heat-5 text-ground", "bg-heat-6 text-ground"];

function HeatStrip({ days, date, pick }: { days: DayRow[]; date: string; pick: (d: string) => void }) {
  const max = Math.max(1, ...days.map((d) => d.hits));
  const current = useRef<HTMLButtonElement>(null);
  // Braces matter: newer Chromium returns a Promise from scrollIntoView, and an effect may only return a cleanup.
  useEffect(() => {
    current.current?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [date]);
  return (
    <div className="overflow-x-auto rounded-2 border border-hairline" role="group" aria-label="Sessions with screener hits">
      <div className="flex w-max">
        {days.map((d, i) => {
          const on = d.date === date;
          const month = d.date.slice(0, 7) !== days[i - 1]?.date.slice(0, 7);
          return (
            <button
              key={d.date}
              ref={on ? current : undefined}
              type="button"
              onClick={() => pick(d.date)}
              aria-pressed={on}
              aria-label={`${d.date}: ${d.hits} hits`}
              className={cn("relative flex h-[72px] w-9 shrink-0 flex-col items-center justify-end border-l border-hairline pb-1 first:border-l-0", month && i > 0 && "border-l-ink")}
            >
              {month && <span className="num absolute left-1 top-0.5 text-[12px] text-ink-dim">{d.date.slice(2, 7)}</span>}
              <span className={cn("num flex h-6 w-7 items-center justify-center rounded-1 text-[12px]", HEAT[Math.min(5, Math.floor((d.hits / max) * 5.999))], on && "outline-2 outline-offset-1 outline-ink")}>{d.hits}</span>
              <span className="num text-[12px] leading-none text-ink-dim">{d.date.slice(8)}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export default function Screener() {
  const mode = useMode();
  const href = useHref();
  const set = useSetQuery();
  const reduce = useReducedMotion();
  const days = useApi<DayRow[]>(`/days?mode=${mode}`);
  const meta = useApi<Meta>("/meta");
  // /api/days also lists fill- or exit-only sessions (hits 0); the screener steps through sessions that flagged something.
  const list = (days.data ?? []).filter((d) => d.hits > 0);
  const date = useSearchParams().get("date") ?? list.at(-1)?.date ?? null;
  const day = useApi<Day>(date ? `/day/${date}?mode=${mode}` : null);
  const [sel, setSel] = useState<string | null>(null);
  // The open chart belongs to one session: drop it whenever the date changes (strip, Prev/Next, arrow keys).
  const [selDate, setSelDate] = useState(date);
  if (selDate !== date) { setSelDate(date); setSel(null); }

  const i = list.findIndex((d) => d.date === date);
  const prev = i > 0 ? list[i - 1]?.date : undefined;
  const next = i >= 0 ? list[i + 1]?.date : undefined;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.metaKey || e.ctrlKey || e.altKey || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) || document.querySelector("[role=dialog]")) return;
      const to = e.key === "ArrowLeft" ? prev : e.key === "ArrowRight" ? next : undefined;
      if (to) { e.preventDefault(); set({ date: to }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [prev, next, set]);

  const groups = useMemo(() => {
    const m = new Map<string, Hit[]>();
    for (const h of day.data?.hits ?? []) m.set(h.screener, [...(m.get(h.screener) ?? []), h]);
    return [...m.entries()];
  }, [day.data]);
  const row = list[i];

  return (
    <>
      <PageHead title="Daily screener">
        What each screener flagged at the close of a session, the levels it set, and whether the simulated order filled in exit mode <span className="num text-ink">{mode}</span>.
      </PageHead>

      <Top10Section n="01" />

      <div className="mt-12">
      {days.error && <ErrorState error={days.error} />}
      {days.loading && <Skeleton rows={3} />}
      {days.data && !list.length && (
        <Empty title="No screener hits on file.">
          backtest_signals.csv is missing or empty, so there are no sessions to list. It is written by <Cmd>uv run python backtest.py</Cmd> in services/eod-bot; a run in progress writes it at the end. Trades already on file are under{" "}
          <Link className="link" href={href("/trades")}>03 Trades</Link>.
        </Empty>
      )}

      {date && list.length > 0 && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <Button disabled={!prev} onClick={() => prev && set({ date: prev })} aria-keyshortcuts="ArrowLeft">← Prev session</Button>
            <Button disabled={!next} onClick={() => next && set({ date: next })} aria-keyshortcuts="ArrowRight">Next session →</Button>
            <h2 className="num text-[17px] font-medium">{date}</h2>
            {row && <span className="num whitespace-normal text-ink-dim">{row.hits} hits · {row.screeners} screeners · {row.entered} entered · {row.exited} exited</span>}
            <Link className="link ml-auto" href={href(`/day/${date}`)}>Open day journal</Link>
          </div>
          <HeatStrip days={list} date={date} pick={(d) => set({ date: d })} />
          <p className="mt-2 text-caption text-ink-dim">Each cell is one session; the number is its hit count. Keys <kbd className="num">←</kbd> <kbd className="num">→</kbd> step sessions.</p>

          {day.error && <div className="mt-8"><ErrorState error={day.error} /></div>}
          {day.loading && <Skeleton rows={8} className="mt-8" />}
          {day.data && !groups.length && <div className="mt-8"><Empty title={`No screener fired on ${date}.`}>Pick another session from the strip.</Empty></div>}
          <div className="mt-10">
            {groups.map(([name, hits], gi) => {
              const open = hits.find((h) => `${h.symbol}|${h.screener}` === sel);
              return (
                <Section key={name} n={String(gi + 2).padStart(2, "0")} title={name} note={`${hits.length} ${hits.length === 1 ? "hit" : "hits"}`}>
                  <p className="num mb-3 whitespace-normal text-ink-dim">when {meta.data?.screeners.find((s) => s.name === name)?.when ?? "…"}</p>
                  <HitsTable hits={hits} mode={mode} label={`${name} hits on ${date}`} selected={sel ?? undefined} onSelect={(h) => { const id = `${h.symbol}|${h.screener}`; setSel(sel === id ? null : id); }} />
                  <AnimatePresence initial={false}>
                    {open && (
                      <motion.div key={sel} initial={{ opacity: 0, y: reduce ? 0 : 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.2 } }} transition={{ duration: 0.48, ease: [0.2, 0.7, 0.2, 1] }}>
                        <HitPanel hit={open} meta={meta.data} />
                      </motion.div>
                    )}
                  </AnimatePresence>
                </Section>
              );
            })}
          </div>
        </>
      )}
      </div>
    </>
  );
}
