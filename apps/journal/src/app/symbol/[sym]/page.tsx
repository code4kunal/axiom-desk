"use client";
import { useParams } from "next/navigation";
import { useMemo } from "react";
import { HitsTable, IntradayTable, TradesTable } from "@/components/bits";
import { CandleChart, type Mark } from "@/components/chart";
import { BarsState } from "@/components/hit-panel";
import { Reveal } from "@/components/reveal";
import { PageHead } from "@/components/shell";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { type Bar, type SymbolData, useApi, useMode } from "@/lib/api";
import { dir } from "@/lib/fmt";

export default function SymbolHistory() {
  const mode = useMode();
  const symbol = decodeURIComponent(useParams<{ sym: string }>().sym).toUpperCase();
  const data = useApi<SymbolData>(`/symbol/${encodeURIComponent(symbol)}?mode=${mode}`);
  const bars = useApi<Bar[]>(`/bars/${encodeURIComponent(symbol)}`);
  const d = data.data;

  const marks = useMemo((): Mark[] => {
    if (!d) return [];
    // One hit marker per date even when several screeners fired; the hits table names them.
    const hits = [...new Set(d.hits.map((h) => h.date))].map((date): Mark => ({ date, role: "magnet", shape: "circle", position: "aboveBar", text: "Screener hit" }));
    const trades = d.trades.flatMap((t): Mark[] => [
      { date: t.fill, role: "ink", shape: "arrowUp", position: "belowBar", text: "Fill" },
      ...(t.open ? [] : [{ date: t.exit_date, role: dir(t.net_r) === "up" ? "up" : "down", shape: "arrowDown", position: "aboveBar", text: dir(t.net_r) === "up" ? "Exit, win" : "Exit, loss" } satisfies Mark]),
    ]);
    return [...hits, ...trades];
  }, [d]);

  return (
    <>
      <PageHead title={symbol}>
        Every screener hit and every simulated trade on this symbol in exit mode <span className="num text-ink">{mode}</span>.
      </PageHead>
      {data.error && <ErrorState error={data.error} />}

      <Section n="01" title="Daily chart" note="adjusted for splits and bonuses · full history on file">
        <BarsState bars={bars} symbol={symbol} />
        {bars.data && bars.data.length > 0 && (
          <div className="rounded-2 border border-hairline">
            <CandleChart storeKey={symbol} bars={bars.data} marks={marks} label={`${symbol} daily candles with screener hits and simulated entries and exits marked`} className="h-[380px] md:h-[480px]" />
          </div>
        )}
        <p className="mt-2 text-caption text-ink-dim">Simulated fills and exits. Drag to pan, scroll to zoom; Line, Trend and Note draw on the chart and stay in this browser.</p>
      </Section>

      {data.loading && <Skeleton rows={8} className="mt-12" />}
      {d && (
        <>
          <Reveal i={1}>
            <Section n="02" title="Trades" note={`${d.trades.length} simulated in mode ${mode}`}>
              {d.trades.length ? <TradesTable trades={d.trades} label={`Simulated trades on ${symbol}`} /> : <Empty title={`No simulated trade on ${symbol} in mode ${mode}.`}>Try another exit mode, or check the hits below for orders that never filled.</Empty>}
            </Section>
          </Reveal>
          <Reveal i={2}>
            <Section n="03" title="Screener hits" note={`${d.hits.length} on file`}>
              {d.hits.length ? <HitsTable hits={d.hits} mode={mode} label={`Screener hits on ${symbol}`} showScreener /> : (
                <Empty title={`No screener hit on file for ${symbol}.`}>Hits come from backtest_signals.csv, written by <Cmd>uv run python backtest.py</Cmd>.</Empty>
              )}
            </Section>
          </Reveal>
          <Reveal i={3}>
            <Section n="04" title="15-minute strong start">
              {d.intraday.length ? <IntradayTable rows={d.intraday} label={`15-minute strong-start tests on ${symbol}`} /> : <Empty title="No 15-minute test row for this symbol." />}
            </Section>
          </Reveal>
        </>
      )}
    </>
  );
}
