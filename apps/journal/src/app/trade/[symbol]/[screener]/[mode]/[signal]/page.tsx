"use client";
import { useParams } from "next/navigation";
import { useMemo } from "react";
import { DayLink, featureItems, IntradayTable, R, SymbolLink, Telemetry, Why, WhyFired } from "@/components/bits";
import { CandleChart, type Level, type Mark } from "@/components/chart";
import { BarsState, levels } from "@/components/hit-panel";
import { Reveal } from "@/components/reveal";
import { PageHead } from "@/components/shell";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { type Bar, type Meta, type SymbolData, useApi } from "@/lib/api";
import { addDays, dir, fmtNum, fmtPct, fmtPx, fmtRank } from "@/lib/fmt";

export default function TradeDetail() {
  const p = useParams<{ symbol: string; screener: string; mode: string; signal: string }>();
  const symbol = decodeURIComponent(p.symbol).toUpperCase();
  // The mode in the path wins over ?mode=: the link names one exact simulated trade.
  const data = useApi<SymbolData>(`/symbol/${encodeURIComponent(symbol)}?mode=${p.mode}`);
  const meta = useApi<Meta>("/meta");
  const t = data.data?.trades.find((x) => x.screener === p.screener && x.signal === p.signal);
  const bars = useApi<Bar[]>(t ? `/bars/${encodeURIComponent(symbol)}?start=${addDays(t.signal, -100)}&end=${addDays(t.exit_date, 50)}` : null);
  const bars15 = useApi<(Bar & { source: string })[]>(t ? `/bars15/${encodeURIComponent(symbol)}?day=${t.fill}` : null);

  // Exactly signal-60 to exit+30 sessions, cut from the calendar window that was fetched.
  const win = useMemo(() => {
    const b = bars.data ?? [];
    if (!t || !b.length) return b;
    const s = b.findIndex((x) => x.date >= t.signal);
    const e = b.filter((x) => x.date <= t.exit_date).length - 1;
    return b.slice(Math.max(0, (s < 0 ? 0 : s) - 60), (e < 0 ? b.length : e) + 31);
  }, [bars.data, t]);

  const marks = useMemo((): Mark[] => {
    if (!t) return [];
    const out: Mark[] = [
      { date: t.signal, role: "magnet", shape: "circle", position: "aboveBar", text: "Signal" },
      { date: t.fill, role: "ink", shape: "arrowUp", position: "belowBar", text: "Fill" },
    ];
    out.push(t.open
      ? { date: t.exit_date, role: "magnet", shape: "square", position: "aboveBar", text: "Still open" }
      : { date: t.exit_date, role: dir(t.net_r) === "up" ? "up" : "down", shape: "arrowDown", position: "aboveBar", text: "Exit" });
    return out;
  }, [t]);
  const lv = useMemo(() => (t ? levels(t, "Fill") : []), [t]);

  const first = bars15.data?.[0];
  const lv15 = useMemo((): Level[] => {
    if (!first || !t) return [];
    return [{ price: first.low, title: "15m stop", role: "down", style: "dashed" }, { price: t.entry, title: "Fill", role: "ink", style: "solid" }];
  }, [first, t]);
  const intraday = (data.data?.intraday ?? []).filter((x) => x.screener === p.screener && x.signal === p.signal);

  return (
    <>
      <PageHead title={`${symbol} trade`}>
        One simulated trade: <span className="num text-ink">{p.screener}</span> signal of <span className="num text-ink">{p.signal}</span>, exit mode <span className="num text-ink">{p.mode}</span>. Check the entry and the exit against the candles.
      </PageHead>

      {data.error && <ErrorState error={data.error} />}
      {data.loading && <Skeleton rows={10} />}
      {data.data && !t && (
        <Empty title="This trade is not in the current trades file.">
          No {p.screener} trade on {symbol} with signal {p.signal} in mode {p.mode}. The file may have been rewritten by a newer <Cmd>backtest.py</Cmd> run. See the symbol history: <SymbolLink symbol={symbol} />.
        </Empty>
      )}

      {t && (
        <>
          <Reveal i={0}>
            <Section n="01" title="Daily chart" note="adjusted for splits and bonuses · signal −60 to exit +30 sessions">
              <BarsState bars={bars} symbol={symbol} />
              {win.length > 0 && (
                <div className="rounded-2 border border-hairline">
                  <CandleChart storeKey={symbol} bars={win} marks={marks} levels={lv} label={`${symbol} daily candles with the signal, entry and exit marked, and entry, stop and target lines`} className="h-[380px] md:h-[480px]" />
                </div>
              )}
              <p className="mt-2 text-caption text-ink-dim">
                Up candles are hollow, down candles filled{t.target ? "" : "; no fixed target in this mode or file"}. Prices are adjusted, so they can differ from the traded price on the day.
              </p>
            </Section>
          </Reveal>

          <Reveal i={1}>
            <Section n="02" title="Exit reason" note={t.open ? "still open at the end of the backtest" : `closed ${t.exit_date}`}>
              <div className="mb-3 flex flex-wrap items-center gap-3">
                <Why why={t.why} r={t.net_r} />
                <R value={t.net_r} className="text-[17px] font-medium" />
                <span className="text-ink-dim">net of cost</span>
              </div>
              <Telemetry
                items={[
                  ["signal", <DayLink key="s" date={t.signal} />],
                  ["fill", <DayLink key="f" date={t.fill} />],
                  ["exit", <DayLink key="e" date={t.exit_date} />],
                  ["hold, sessions", String(t.hold)],
                  ["entry", fmtPx(t.entry)],
                  ["exit price", fmtPx(t.exit)],
                  ["stop", fmtPx(t.stop)],
                  ["target", fmtPx(t.target)],
                  ["stop distance", fmtPct(t.sl_pct)],
                  ["gross R", <R key="r" value={t.r} />],
                  ["net R", <R key="n" value={t.net_r} />],
                ]}
              />
              <p className="mt-2 text-caption text-ink-dim">The backtest does not record the best or worst excursion during the hold, so none is shown.</p>
            </Section>
          </Reveal>

          <Reveal i={2}>
            <Section n="03" title="Entry reason" note={`${t.screener} rule with this trade's values`}>
              <div className="rounded-2 border border-hairline p-3">
                <WhyFired screener={meta.data?.screeners.find((s) => s.name === t.screener)} row={t} />
              </div>
              <p className="label mb-2 mt-4 text-ink-dim">Relative strength and market regime at the signal</p>
              <Telemetry
                items={[
                  ["RS 5 pctile", fmtRank(t.rs_5)],
                  ["RS 21 pctile", fmtRank(t.rs_21)],
                  ["RS 63 pctile", fmtRank(t.rs_rank)],
                  ["exposure", fmtNum(t.exposure)],
                  ["T2108", fmtNum(t.t2108, 1)],
                  ["ratio10", fmtNum(t.ratio10)],
                  ["Nifty ext 50", fmtPct(t.nifty_ext50)],
                ]}
              />
              {featureItems(t).length > 0 && <><p className="label mb-2 mt-4 text-ink-dim">Setup features</p><Telemetry items={featureItems(t)} /></>}
            </Section>
          </Reveal>

          <Reveal i={3}>
            <Section n="04" title="Fill day, 15-minute" note={`${t.fill} IST · strong-start stop = first candle low`}>
              {bars15.error && <ErrorState error={bars15.error} />}
              {bars15.loading && <Skeleton rows={6} />}
              {bars15.data && !bars15.data.length && <Empty title={`No 15-minute bars for ${symbol} on ${t.fill}.`}>Intraday bars exist only for the sessions exported by <Cmd>uv run python ui_export.py</Cmd>.</Empty>}
              {bars15.data && bars15.data.length > 0 && (
                <div className="rounded-2 border border-hairline">
                  <CandleChart storeKey={symbol} bars={bars15.data} levels={lv15} label={`${symbol} 15-minute candles on ${t.fill} with the first candle low marked as the strong-start stop`} className="h-[320px]" />
                </div>
              )}
              <div className="mt-4">
                {intraday.length ? <IntradayTable rows={intraday} label={`15-minute strong-start tests for ${symbol}`} /> : <Empty title="No 15-minute strong-start row for this signal." />}
              </div>
            </Section>
          </Reveal>
        </>
      )}
    </>
  );
}
