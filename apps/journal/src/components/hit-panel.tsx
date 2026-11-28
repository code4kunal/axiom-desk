"use client";
import { useMemo } from "react";
import { featureItems, Stamp, Telemetry, WhyFired } from "@/components/bits";
import { CandleChart, type Level, type Mark } from "@/components/chart";
import { Cmd, Empty, ErrorState, Skeleton } from "@/components/ui/state";
import { type Bar, type Hit, type Meta, MODES, useApi } from "@/lib/api";
import { addDays, fmtRank } from "@/lib/fmt";

/** Entry solid ink, stop dashed down, target dotted up: the three lines differ by stroke, not only hue. */
export function levels(x: { entry?: number | null; stop?: number | null; target?: number | null }, entry = "Trigger"): Level[] {
  const out: Level[] = [];
  if (x.entry) out.push({ price: x.entry, title: entry, role: "ink", style: "solid" });
  if (x.stop) out.push({ price: x.stop, title: "Stop", role: "down", style: "dashed" });
  if (x.target) out.push({ price: x.target, title: "Target", role: "up", style: "dotted" });
  return out;
}

export function BarsState({ bars, symbol }: { bars: { data?: Bar[]; error?: string; loading: boolean }; symbol: string }) {
  if (bars.error) return <ErrorState error={bars.error} />;
  if (bars.loading) return <Skeleton rows={8} />;
  if (bars.data && !bars.data.length)
    return <Empty title={`No daily bars for ${symbol} in this window.`}>The bar snapshot is written by <Cmd>uv run python ui_export.py</Cmd> in services/eod-bot.</Empty>;
  return null;
}

/** Chart and "why it fired" for one screener hit: about 120 sessions around the signal date. */
export function HitPanel({ hit, meta }: { hit: Hit; meta?: Meta }) {
  const bars = useApi<Bar[]>(`/bars/${encodeURIComponent(hit.symbol)}?start=${addDays(hit.date, -135)}&end=${addDays(hit.date, 45)}`);
  const marks = useMemo((): Mark[] => [{ date: hit.date, role: "magnet", shape: "circle", position: "aboveBar", text: "Signal" }], [hit.date]);
  const lv = useMemo(() => levels(hit), [hit]);
  const statuses = MODES.map((m) => [m, hit[`${m}_status`]] as const).filter((x): x is readonly [string, string] => typeof x[1] === "string");
  return (
    <div className="mt-3 rounded-2 border border-hairline">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b border-hairline px-3 py-2">
        <h3 className="num text-[15px] font-medium">{hit.symbol}</h3>
        <span className="text-ink-dim">{hit.screener} · signal {hit.date} · daily, adjusted</span>
      </header>
      <div className="grid xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0 border-b border-hairline xl:border-b-0 xl:border-r">
          <BarsState bars={bars} symbol={hit.symbol} />
          {bars.data && bars.data.length > 0 && <CandleChart storeKey={hit.symbol} bars={bars.data} marks={marks} levels={lv} label={`${hit.symbol} daily candles around the ${hit.date} signal with entry, stop and target lines`} className="h-[360px]" />}
        </div>
        <div className="min-w-0 p-3">
          <p className="label mb-2 text-ink-dim">Why it fired</p>
          <WhyFired screener={meta?.screeners.find((s) => s.name === hit.screener)} row={hit} />
          <p className="label mb-2 mt-4 text-ink-dim">RS percentile 5 / 21 / 63</p>
          <p className="num">{fmtRank(hit.rs_5)} / {fmtRank(hit.rs_21)} / {fmtRank(hit.rs_rank)}</p>
          {statuses.length > 0 && (
            <>
              <p className="label mb-2 mt-4 text-ink-dim">Status by exit mode</p>
              <ul className="flex flex-col gap-1">
                {statuses.map(([m, s]) => <li key={m} className="flex items-center justify-between gap-2"><span className="num">{m}</span><Stamp tone={s === "filled" ? "text-ink" : "text-ink-dim"}>{s}</Stamp></li>)}
              </ul>
            </>
          )}
        </div>
      </div>
      {featureItems(hit).length > 0 && <div className="border-t border-hairline p-3"><Telemetry items={featureItems(hit)} /></div>}
    </div>
  );
}
