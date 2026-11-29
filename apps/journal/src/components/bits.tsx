"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { type Hit, type Intraday, type Screener, type Trade, tradeHref, useHref } from "@/lib/api";
import { cn } from "@/lib/cn";
import { annotate, DASH, dir, fmtNum, fmtPct, fmtPx, fmtR, fmtRank } from "@/lib/fmt";
import { Table, Td, Th } from "@/components/ui/table";

const GLYPH = { up: "▲", down: "▼", flat: "◆" };
const TONE = { up: "text-c-up", down: "text-c-down", flat: "text-ink-dim" };

/** R with sign and glyph: direction never rests on colour alone. */
export function R({ value, className, unit }: { value: number | null | undefined; className?: string; unit?: string }) {
  const d = dir(value);
  if (value === null || value === undefined) return <span className={cn("num text-ink-dim", className)}>{DASH}</span>;
  return (
    <span className={cn("num", TONE[d], className)}>
      <span aria-hidden className="mr-1 text-[9px]">{GLYPH[d]}</span>
      {unit ? `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(1)}${unit}` : fmtR(value)}
    </span>
  );
}

export const Stamp = ({ children, tone = "text-ink-dim", title }: { children: ReactNode; tone?: string; title?: string }) => (
  <span className={cn("stamp", tone)} title={title}>{children}</span>
);

/** Exit reason as an outline stamp; the word is the cue, the colour only repeats it. */
export function Why({ why, r }: { why: string | null | undefined; r?: number | null }) {
  if (!why) return <span className="text-ink-dim">{DASH}</span>;
  return <Stamp tone={why === "open" ? "text-c-magnet" : TONE[dir(r)]}>{why}</Stamp>;
}

export function SymbolLink({ symbol }: { symbol: string }) {
  const href = useHref();
  return <Link href={href(`/symbol/${encodeURIComponent(symbol)}`)} className="link num font-medium" data-tap>{symbol}</Link>;
}

export function DayLink({ date }: { date: string | null | undefined }) {
  const href = useHref();
  if (!date) return <span className="num text-ink-dim">{DASH}</span>;
  return <Link href={href(`/day/${date}`)} className="link num">{date}</Link>;
}

/** The screener's `when` rule with this row's known feature values printed beside each term. */
export function WhyFired({ screener, row }: { screener: Screener | undefined; row: Record<string, unknown> }) {
  if (!screener) return <p className="text-ink-dim">Rule not found in config.yaml for this screener.</p>;
  return (
    <div>
      <p className="num whitespace-normal leading-[1.9] text-ink">
        {annotate(screener.when, row).map((t, i) =>
          t.value === undefined ? (
            <span key={i} className={/^(and|or|not)$/.test(t.text.trim()) ? "text-ink-dim" : undefined}>{t.text}</span>
          ) : (
            <span key={i} className="whitespace-nowrap">
              {t.text}
              <span className="mx-1 rounded-1 border border-c-magnet-mark px-1 text-c-magnet">{fmtNum(t.value, Math.abs(t.value) >= 100 ? 0 : 3)}</span>
            </span>
          ),
        )}
      </p>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {(["entry", "stop", "target"] as const).map((k) => (
          <div key={k} className="contents">
            <dt className="label pt-1 text-ink-dim">{k}</dt>
            <dd className="num whitespace-normal">{screener[k]}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

const FEATURES = ["ret_63", "adr_20", "rvol", "rsi_14", "atr_ext_50", "move_pct", "flag_depth", "tight_5", "flag_vol_ratio", "dryup_vol_ratio", "breakout_vol_x", "base_depth", "thrust_pct", "give_back"];

/** Telemetry block: hairline cells that butt. Only features the row actually has; nothing is invented. */
export function Telemetry({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-2 overflow-hidden rounded-2 border border-hairline sm:grid-cols-3 xl:grid-cols-4">
      {items.map(([k, v]) => (
        <div key={k} className="-mb-px -mr-px min-w-0 border-b border-r border-hairline px-3 py-2">
          <dt className="label [overflow-wrap:anywhere] text-ink-dim">{k}</dt>
          <dd className="num mt-1 text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function featureItems(row: Record<string, unknown>): [string, ReactNode][] {
  return FEATURES.filter((k) => typeof row[k] === "number").map((k) => [k, fmtNum(row[k] as number, 3)]);
}

export const slPct = (h: { entry: number | null; stop: number | null; sl_pct?: number | null }) =>
  h.sl_pct ?? (h.entry && h.stop ? (h.entry - h.stop) / h.entry : null);

export function TradesTable({ trades, label, exitCols = true }: { trades: Trade[]; label: string; exitCols?: boolean }) {
  const href = useHref();
  return (
    <Table aria-label={label}>
      <thead>
        <tr>
          <Th>Symbol</Th><Th>Screener</Th><Th>Signal</Th><Th>Fill</Th><Th num>Entry</Th><Th num>Stop</Th><Th num>SL %</Th><Th num>RS 63</Th>
          {exitCols && <><Th>Exit</Th><Th num>Hold</Th><Th>Exit reason</Th><Th num>Net R</Th></>}
          <Th>Detail</Th>
        </tr>
      </thead>
      <tbody>
        {trades.map((t) => (
          <tr key={`${t.symbol}-${t.screener}-${t.signal}-${t.mode}`}>
            <Td><SymbolLink symbol={t.symbol} /></Td>
            <Td>{t.screener}</Td>
            <Td><DayLink date={t.signal} /></Td>
            <Td><DayLink date={t.fill} /></Td>
            <Td num>{fmtPx(t.entry)}</Td>
            <Td num>{fmtPx(t.stop)}</Td>
            <Td num>{fmtPct(t.sl_pct)}</Td>
            <Td num>{fmtRank(t.rs_rank)}</Td>
            {exitCols && <>
              <Td><DayLink date={t.exit_date} /></Td>
              <Td num>{t.hold}</Td>
              <Td><Why why={t.why} r={t.net_r} /></Td>
              <Td num><R value={t.net_r} /></Td>
            </>}
            <Td><Link href={href(tradeHref(t))} className="link" data-tap>Chart</Link></Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function IntradayTable({ rows, label }: { rows: Intraday[]; label: string }) {
  return (
    <Table aria-label={label}>
      <thead>
        <tr><Th>Symbol</Th><Th>Day</Th><Th>Variant</Th><Th>Mode</Th><Th>Status</Th><Th>Reason</Th><Th num>Gap</Th><Th num>RVol</Th><Th num>SL %</Th><Th num>Entry</Th><Th num>Exit</Th><Th>Exit reason</Th><Th num>R</Th></tr>
      </thead>
      <tbody>
        {rows.map((x, i) => (
          <tr key={i}>
            <Td><SymbolLink symbol={x.symbol} /></Td>
            <Td><DayLink date={x.day} /></Td>
            <Td>{x.variant}</Td>
            <Td className="num">{x.mode}</Td>
            <Td><Stamp tone={x.status === "filled" ? "text-ink" : "text-ink-dim"}>{x.status}</Stamp></Td>
            <Td className="min-w-64 whitespace-normal">{x.reason ?? DASH}</Td>
            <Td num>{fmtPct(x.gap)}</Td>
            <Td num>{fmtNum(x.rvol)}</Td>
            <Td num>{fmtPct(x.sl_pct)}</Td>
            <Td num>{fmtPx(x.entry)}</Td>
            <Td num>{fmtPx(x.exit)}</Td>
            <Td><Why why={x.why} r={x.r} /></Td>
            <Td num><R value={x.r} /></Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function HitsTable({ hits, mode, label, selected, onSelect, showScreener }: { hits: Hit[]; mode: string; label: string; selected?: string; onSelect?: (h: Hit) => void; showScreener?: boolean }) {
  return (
    <Table aria-label={label}>
      <thead>
        <tr>
          <Th>Symbol</Th>{showScreener && <Th>Screener</Th>}{showScreener && <Th>Date</Th>}<Th>Confluence</Th><Th num>RS 5</Th><Th num>RS 21</Th><Th num>RS 63</Th><Th num>Close</Th><Th num>Entry</Th><Th num>Stop</Th><Th num>Target</Th><Th num>SL %</Th><Th>Status · {mode}</Th>
          {onSelect && <Th>Chart</Th>}
        </tr>
      </thead>
      <tbody>
        {hits.map((h) => {
          const id = `${h.symbol}|${h.screener}`;
          const on = selected === id;
          const status = h[`${mode}_status`] as string | undefined;
          return (
            <tr key={`${id}|${h.date}`} aria-selected={onSelect ? on : undefined} className={on ? "[&>td]:bg-raised" : undefined}>
              <Td><SymbolLink symbol={h.symbol} /></Td>
              {showScreener && <Td>{h.screener}</Td>}
              {showScreener && <Td><DayLink date={h.date} /></Td>}
              <Td>{(h.confluence ?? 1) > 1 ? <Stamp tone="text-c-magnet" title="Distinct screeners that fired on this symbol within 14 days">×{h.confluence} screeners</Stamp> : <span className="text-ink-dim">{DASH}</span>}</Td>
              <Td num>{fmtRank(h.rs_5)}</Td>
              <Td num>{fmtRank(h.rs_21)}</Td>
              <Td num>{fmtRank(h.rs_rank)}</Td>
              <Td num>{fmtPx(h.close)}</Td>
              <Td num>{fmtPx(h.entry)}</Td>
              <Td num>{fmtPx(h.stop)}</Td>
              <Td num>{fmtPx(h.target)}</Td>
              <Td num>{fmtPct(slPct(h))}</Td>
              <Td>{status ? <Stamp tone={status === "filled" ? "text-ink" : status === "position open" ? "text-c-magnet" : "text-ink-dim"}>{status}</Stamp> : DASH}</Td>
              {onSelect && <Td><button type="button" className="link" aria-pressed={on} onClick={() => onSelect(h)}>{on ? "Close" : "Open"}</button></Td>}
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}
