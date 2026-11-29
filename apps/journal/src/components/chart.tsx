"use client";
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type AutoscaleInfo,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleItem } from "@/components/ui/toggle-group";
import { type Bar, useTheme } from "@/lib/api";
import { cn } from "@/lib/cn";
import { type Drawing, load as loadDrawings, newId, type Pt, save as saveDrawings } from "@/lib/drawings";
import { alpha, fmtPx } from "@/lib/fmt";
import { bucket, DAILY_TFS, INTRADAY_TFS, resample, snap, type Tf } from "@/lib/timeframe";

type Role = "up" | "down" | "ink" | "magnet" | "band";
export type Mark = { date: string; role: Role; shape: "arrowUp" | "arrowDown" | "circle" | "square"; position: "aboveBar" | "belowBar"; text?: string };
export type Level = { price: number; title: string; role: Role; style: "solid" | "dashed" | "dotted" };

type Colors = Record<Role | "upText" | "downText" | "inkDim" | "hairline" | "ground", string> & { mono: string };

// lightweight-charts draws on canvas: it needs resolved colours, so they are read from the tokens at
// runtime and the chart is rebuilt when data-theme flips.
function readColors(): Colors {
  const s = getComputedStyle(document.documentElement);
  const v = (n: string) => s.getPropertyValue(n).trim();
  return {
    up: v("--color-c-up-mark"),
    down: v("--color-c-down-mark"),
    upText: v("--color-c-up"),
    downText: v("--color-c-down"),
    magnet: v("--color-c-magnet-mark"),
    band: v("--color-c-band-mark"),
    ink: v("--color-ink"),
    inkDim: v("--color-ink-dim"),
    hairline: v("--color-hairline"),
    ground: v("--color-ground"),
    mono: getComputedStyle(document.body).getPropertyValue("--ff-mono").trim() || "monospace",
  };
}

// Quiet canvas: no grid, faint crosshair, hairline axes. Attribution logo stays (licence notice).
function makeChart(el: HTMLElement, c: Colors): IChartApi {
  return createChart(el, {
    autoSize: true,
    grid: { vertLines: { visible: false }, horzLines: { visible: false } },
    rightPriceScale: { borderColor: c.hairline },
    leftPriceScale: { borderColor: c.hairline },
    timeScale: { borderColor: c.hairline, timeVisible: true, secondsVisible: false, rightOffset: 4 },
    layout: { background: { color: c.ground }, textColor: c.inkDim, fontFamily: `${c.mono}, monospace`, fontSize: 11, panes: { separatorColor: c.hairline, enableResize: false } },
    crosshair: { vertLine: { color: alpha(c.inkDim, 0.4), labelBackgroundColor: c.ink }, horzLine: { color: alpha(c.inkDim, 0.4), labelBackgroundColor: c.ink } },
  });
}

/** `build` must be stable (useCallback over memoised inputs): a new identity rebuilds the chart. */
function useChart(build: (chart: IChartApi, c: Colors) => void) {
  const ref = useRef<HTMLDivElement>(null);
  const theme = useTheme();
  useEffect(() => {
    if (!ref.current) return;
    const c = readColors();
    const chart = makeChart(ref.current, c);
    build(chart, c);
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [theme, build]);
  return ref;
}

const NONE: never[] = [];
const STYLE = { solid: LineStyle.Solid, dashed: LineStyle.Dashed, dotted: LineStyle.Dotted };

// 15m bars carry +05:30; the chart has no timezone support, so IST wall-clock is shifted into its UTC axis.
const toTime = (date: string): Time =>
  date.length > 10 ? ((Math.floor(new Date(date).getTime() / 1000) + 19800) as UTCTimestamp) : date;

/** Candles per DESIGN §8.3: up hollow with an outline, down filled; volume a quiet strip underneath.
 *  Levels and marks carry no text on the canvas: the legend under the chart names them. With
 *  `storeKey`, the toolbar adds timeframes and line / trend / note drawings kept per symbol. */
export function CandleChart({ bars, marks = NONE, levels = NONE, label, className = "h-[420px]", storeKey }: { bars: Bar[]; marks?: Mark[]; levels?: Level[]; label: string; className?: string; storeKey?: string }) {
  const intraday = (bars[0]?.date.length ?? 0) > 10;
  const tfs = intraday ? INTRADAY_TFS : DAILY_TFS;
  const [tf, setTf] = useState<Tf>(tfs[0]!);
  const view = useMemo(() => resample(bars, tfs.includes(tf) ? tf : tfs[0]!), [bars, tf, tfs]);
  const keys = useMemo(() => view.map((b) => b.date), [view]);
  const key = storeKey && `${storeKey}${intraday ? ":15m" : ""}`;
  const [store, setStore] = useState(() => ({ key, ds: key ? loadDrawings(key) : [] }));
  if (store.key !== key) setStore({ key, ds: key ? loadDrawings(key) : [] }); // symbol changed in place
  const drawings = store.ds;
  const setDrawings = (ds: Drawing[]) => {
    setStore({ key, ds });
    if (key) saveDrawings(key, ds);
  };
  const [tool, setTool] = useState<Tool>("none");
  const [pending, setPending] = useState<Pt | null>(null); // first click of a trend line
  const [noteAt, setNoteAt] = useState<Pt | null>(null);
  const theme = useTheme();
  const host = useRef<HTMLDivElement>(null);
  const api = useRef<Api | null>(null);
  const onClick = useRef<(p: MouseEventParams<Time>) => void>(() => {});

  useEffect(() => {
    if (!host.current) return;
    const c = readColors();
    const chart = makeChart(host.current, c);
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: "transparent", borderUpColor: c.up, wickUpColor: c.up,
      downColor: c.down, borderDownColor: c.down, wickDownColor: c.down,
      priceLineVisible: false, lastValueVisible: false,
      // Price lines are not part of autoscale: widen the range so stop and target stay on the pane.
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const r = original();
        if (!r?.priceRange || !levels.length) return r;
        const px = levels.map((l) => l.price);
        return { ...r, priceRange: { minValue: Math.min(r.priceRange.minValue, ...px), maxValue: Math.max(r.priceRange.maxValue, ...px) } };
      },
    });
    candles.setData(view.map((b) => ({ time: toTime(b.date), open: b.open, high: b.high, low: b.low, close: b.close })));
    // Volume in its own short pane: an overlay scale pushes the price axis below zero.
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, 1);
    chart.panes()[0]?.setStretchFactor(6);
    chart.panes()[1]?.setStretchFactor(1);
    volume.setData(view.map((b) => ({ time: toTime(b.date), value: b.volume, color: alpha(b.close >= b.open ? c.up : c.down, 0.25) })));
    for (const l of levels) candles.createPriceLine({ price: l.price, title: "", color: c[l.role], lineWidth: 1, lineStyle: STYLE[l.style], axisLabelVisible: true });
    const have = new Set(keys);
    const text = { up: c.upText, down: c.downText, ink: c.ink, magnet: c.magnet, band: c.band };
    const base = marks
      .map((m) => ({ ...m, date: bucket(m.date, tf) }))
      .filter((m) => have.has(m.date))
      .sort((a, b) => a.date.localeCompare(b.date))
      .map((m): SeriesMarker<Time> => ({ time: toTime(m.date), position: m.position, shape: m.shape, color: text[m.role], size: 1 }));
    const markers = createSeriesMarkers(candles, base);
    chart.subscribeClick((p) => onClick.current(p));
    chart.timeScale().fitContent();
    api.current = { chart, candles, markers, base, c };
    return () => {
      api.current = null;
      chart.remove();
    };
  }, [theme, view, keys, marks, levels, tf]);

  // Drawings sit on top of the built chart and are redrawn on their own, so adding one keeps the zoom.
  useEffect(() => {
    const a = api.current;
    if (!a) return;
    const lines = drawings.flatMap((d) => (d.kind === "hline" ? [a.candles.createPriceLine({ price: d.price, title: "", color: a.c.ink, lineWidth: 1, lineStyle: LineStyle.Solid, axisLabelVisible: true })] : []));
    const trends = drawings.flatMap((d) => {
      if (d.kind !== "trend") return [];
      const pts = [d.a, d.b].map((p) => ({ time: snap(keys, bucket(p.date, tf)), value: p.price })).sort((x, y) => (x.time ?? "").localeCompare(y.time ?? ""));
      if (!pts[0]!.time || pts[0]!.time === pts[1]!.time) return [];
      const s = a.chart.addSeries(LineSeries, { color: a.c.ink, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null });
      s.setData(pts.map((p) => ({ time: toTime(p.time!), value: p.value })));
      return [s];
    });
    const notes = drawings.flatMap((d): SeriesMarker<Time>[] => {
      const t = d.kind === "note" ? snap(keys, bucket(d.at.date, tf)) : undefined;
      return d.kind === "note" && t ? [{ time: toTime(t), position: "atPriceMiddle", price: d.at.price, shape: "square", color: a.c.magnet, size: 0.6, text: d.text.length > 18 ? `${d.text.slice(0, 17)}…` : d.text }] : [];
    });
    const first = pending ? [{ time: toTime(pending.date), position: "atPriceMiddle", price: pending.price, shape: "circle", color: a.c.ink, size: 0.6 } satisfies SeriesMarker<Time>] : [];
    a.markers.setMarkers([...a.base, ...notes, ...first].sort((x, y) => String(x.time).localeCompare(String(y.time))));
    return () => {
      if (api.current !== a) return; // the chart was rebuilt or removed: its lines went with it
      for (const l of lines) a.candles.removePriceLine(l);
      for (const s of trends) a.chart.removeSeries(s);
      a.markers.setMarkers(a.base);
    };
  }, [drawings, pending, keys, tf, theme, view, marks, levels]);

  const finish = (ds: Drawing[]) => {
    setDrawings(ds);
    setPending(null);
    setNoteAt(null);
    setTool("none");
  };
  const pick = (t: Tool) => {
    setTool(t);
    setPending(null);
    setNoteAt(null);
  };

  // The chart subscribes once per build; the handler it calls is refreshed before paint on every render.
  useLayoutEffect(() => {
    onClick.current = (p) => {
      const a = api.current;
      if (tool === "none" || !a || !p.point || p.logical === undefined || (p.paneIndex ?? 0) !== 0) return;
      const price = a.candles.coordinateToPrice(p.point.y);
      const date = keys[Math.min(keys.length - 1, Math.max(0, Math.round(p.logical)))];
      if (price === null || !date) return;
      const at = { date, price: Math.round(price * 100) / 100 };
      if (tool === "hline") finish([...drawings, { id: newId(), kind: "hline", price: at.price }]);
      else if (tool === "note") setNoteAt(at);
      else if (!pending) setPending(at);
      else if (pending.date !== at.date) finish([...drawings, { id: newId(), kind: "trend", a: pending, b: at }]);
    };
  });
  return (
    <div onKeyDown={(e) => e.key === "Escape" && pick("none")}>
      {(tfs.length > 1 || key) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-hairline px-2 py-2">
          <ToggleGroup type="single" value={tf} onValueChange={(v) => v && setTf(v as Tf)} aria-label="Timeframe">
            {tfs.map((t) => (
              <ToggleItem key={t} value={t} aria-label={TF_NAME[t]}>{t}</ToggleItem>
            ))}
          </ToggleGroup>
          {key && (
            <>
              <ToggleGroup type="single" value={tool === "none" ? "" : tool} onValueChange={(v) => pick((v || "none") as Tool)} aria-label="Drawing tool" className="ml-auto">
                <ToggleItem value="hline">Line</ToggleItem>
                <ToggleItem value="trend">Trend</ToggleItem>
                <ToggleItem value="note">Note</ToggleItem>
              </ToggleGroup>
              <Button variant="bare" disabled={!drawings.length} onClick={() => finish(drawings.slice(0, -1))}>Undo</Button>
            </>
          )}
        </div>
      )}
      {tool !== "none" && !noteAt && <p className="px-2 pt-2 text-caption text-ink-dim" role="status">{HINT[tool](!!pending)} · Esc to stop</p>}
      {noteAt && (
        <form
          className="flex items-center gap-2 px-2 pt-2"
          onSubmit={(e) => {
            e.preventDefault();
            const text = String(new FormData(e.currentTarget).get("note") ?? "").trim();
            if (text) finish([...drawings, { id: newId(), kind: "note", at: noteAt, text }]);
          }}
        >
          <label className="text-caption text-ink-dim" htmlFor={`note-${key}`}>Note at {fmtPx(noteAt.price)}</label>
          <input id={`note-${key}`} name="note" autoFocus maxLength={140} className="h-8 min-w-0 flex-1 rounded-2 border border-hairline bg-ground px-2 text-small text-ink" />
          <Button type="submit">Add</Button>
          <Button type="button" variant="bare" onClick={() => setNoteAt(null)}>Cancel</Button>
        </form>
      )}
      <div ref={host} className={cn(className, tool !== "none" && "cursor-crosshair")} role="img" aria-label={label} />
      <Legend levels={levels} marks={marks} />
      {drawings.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 border-t border-hairline px-2 py-2 text-caption text-ink-dim" aria-label="Your drawings">
          {drawings.map((d) => (
            <li key={d.id} className="flex items-center gap-1">
              <span className="num text-ink">{d.kind === "hline" ? `— ${fmtPx(d.price)}` : d.kind === "trend" ? `╱ ${fmtPx(d.a.price)} → ${fmtPx(d.b.price)}` : `■ ${d.text}`}</span>
              <button type="button" className="link" aria-label={`Delete ${d.kind === "note" ? `note ${d.text}` : d.kind === "hline" ? "line" : "trend line"}`} onClick={() => setDrawings(drawings.filter((x) => x.id !== d.id))}>×</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const GLYPH = { arrowUp: "▲", arrowDown: "▼", circle: "●", square: "■" };
const DASH_GLYPH = { solid: "━", dashed: "╍", dotted: "┄" };
const TONE: Record<Role, string> = { up: "text-c-up", down: "text-c-down", ink: "text-ink", magnet: "text-c-magnet", band: "text-ink-dim" };

function Legend({ levels, marks }: { levels: Level[]; marks: Mark[] }) {
  const seen = new Set<string>();
  const items = [
    ...levels.map((l) => ({ k: `l${l.title}`, glyph: DASH_GLYPH[l.style], tone: TONE[l.role], text: `${l.title} ${fmtPx(l.price)}` })),
    ...marks.filter((m) => m.text).map((m) => ({ k: `m${m.text}`, glyph: GLYPH[m.shape], tone: TONE[m.role], text: m.text! })),
  ].filter((i) => i.text.trim() && !seen.has(i.k) && seen.add(i.k));
  if (!items.length) return null;
  return (
    <p className="flex flex-wrap gap-x-4 gap-y-1 border-t border-hairline px-2 py-2 text-caption text-ink-dim">
      {items.map((i) => (
        <span key={i.k}><span className={cn("num", i.tone)}>{i.glyph}</span> {i.text}</span>
      ))}
    </p>
  );
}

type Tool = "none" | "hline" | "trend" | "note";
type Api = { chart: IChartApi; candles: ISeriesApi<"Candlestick">; markers: ISeriesMarkersPluginApi<Time>; base: SeriesMarker<Time>[]; c: Colors };
const TF_NAME: Record<Tf, string> = { "15m": "15 minute", "1h": "1 hour", D: "Daily", W: "Weekly", M: "Monthly" };
const HINT: Record<Exclude<Tool, "none">, (second: boolean) => string> = {
  hline: () => "Click a price to draw a horizontal line",
  trend: (second) => (second ? "Click the second point" : "Click the first point of the trend line"),
  note: () => "Click where the note goes",
};

/** Cumulative net R by exit date (right scale, solid ink); Nifty rebased to 100 (left scale, dashed grey). */
export function EquityChart({ equity, nifty, label, unit = "R" }: { equity: { date: string; value: number }[]; nifty?: { date: string; value: number }[]; label: string; unit?: "R" | "index" }) {
  const ref = useChart(
    useCallback((chart, c) => {
      if (nifty?.length && unit === "index") {
        // Both start at 100 on one scale: the gap between the lines is the edge, or the lack of it.
        chart.addSeries(LineSeries, { color: c.band, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false, title: "Nifty" }).setData(nifty.map((p) => ({ time: p.date, value: p.value })));
        const acct = chart.addSeries(LineSeries, { color: c.ink, lineWidth: 2, priceLineVisible: false, title: "Book" });
        acct.setData(equity.map((p) => ({ time: p.date, value: p.value })));
        acct.createPriceLine({ price: 100, title: "", color: c.inkDim, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: false });
        return;
      }
      if (nifty?.length) {
        chart.applyOptions({ leftPriceScale: { visible: true } });
        chart
          .addSeries(LineSeries, { priceScaleId: "left", color: c.band, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
          .setData(nifty.map((p) => ({ time: p.date, value: p.value })));
      }
      const line = chart.addSeries(LineSeries, { color: c.ink, lineWidth: 2, priceLineVisible: false, priceFormat: { type: "custom", formatter: (v: number) => `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(1)}R` } });
      line.setData(equity.map((p) => ({ time: p.date, value: p.value })));
      line.createPriceLine({ price: 0, title: "0R", color: c.inkDim, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: false });
    }, [equity, nifty, unit]),
  );
  return <div ref={ref} className="h-[320px]" role="img" aria-label={label} />;
}
