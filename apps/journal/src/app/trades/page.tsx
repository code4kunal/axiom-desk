"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { DayLink, R, SymbolLink, Why } from "@/components/bits";
import { PageHead } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Cmd, Empty, ErrorState, Skeleton } from "@/components/ui/state";
import { Table, Td, Th } from "@/components/ui/table";
import { type Meta, type Trade, tradeHref, useApi, useHref, useMode } from "@/lib/api";
import { fmtPct, fmtPx, fmtRank } from "@/lib/fmt";

type Key = "symbol" | "screener" | "signal" | "fill" | "exit_date" | "hold" | "sl_pct" | "rs_rank" | "why" | "net_r";
const COLS: { key: Key; label: string; num?: boolean }[] = [
  { key: "symbol", label: "Symbol" },
  { key: "net_r", label: "Net R", num: true },
  { key: "why", label: "Exit reason" },
  { key: "screener", label: "Screener" },
  { key: "signal", label: "Signal" },
  { key: "fill", label: "Fill" },
  { key: "exit_date", label: "Exit" },
  { key: "hold", label: "Hold", num: true },
  { key: "sl_pct", label: "SL %", num: true },
  { key: "rs_rank", label: "RS 63", num: true },
];
const PAGE = 300;
const field = "num h-8 rounded-2 border border-hairline bg-ground px-2";

export default function Trades() {
  const mode = useMode();
  const href = useHref();
  const meta = useApi<Meta>("/meta");
  const [f, setF] = useState({ screener: "", outcome: "", symbol: "", start: "", end: "" });
  const [sort, setSort] = useState<{ key: Key; asc: boolean }>({ key: "fill", asc: false });
  const [shown, setShown] = useState(PAGE);

  // Server filters: mode, screener, outcome, fill-date range. Symbol is a contains-match here, so a partial name works.
  const q = new URLSearchParams({ mode });
  for (const k of ["screener", "outcome", "start", "end"] as const) if (f[k]) q.set(k, f[k]);
  const trades = useApi<Trade[]>(`/trades?${q}`);

  const rows = useMemo(() => {
    const term = f.symbol.trim().toUpperCase();
    const out = (trades.data ?? []).filter((t) => !term || t.symbol.includes(term));
    const { key, asc } = sort;
    return out.sort((a, b) => {
      const x = a[key], y = b[key];
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""));
      return asc ? c : -c;
    });
  }, [trades.data, f.symbol, sort]);

  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setShown(PAGE); };
  const active = Object.values(f).some(Boolean);

  return (
    <>
      <PageHead title="Trades">
        Every simulated trade in exit mode <span className="num text-ink">{mode}</span>, newest fill first. Open a row to check the entry and exit on the chart.
      </PageHead>

      <form className="mb-4 grid grid-cols-2 gap-3 md:flex md:flex-wrap md:items-end" onSubmit={(e) => e.preventDefault()}>
        <label className="col-span-2 flex flex-col gap-1 md:col-span-1"><span className="label text-ink-dim">Symbol</span>
          <input className={`${field} uppercase`} value={f.symbol} onChange={set("symbol")} placeholder="contains" /></label>
        <label className="flex flex-col gap-1"><span className="label text-ink-dim">Screener</span>
          <select className={field} value={f.screener} onChange={set("screener")}>
            <option value="">all</option>
            {meta.data?.screeners.map((s) => <option key={s.name}>{s.name}</option>)}
          </select></label>
        <label className="flex flex-col gap-1"><span className="label text-ink-dim">Outcome</span>
          <select className={field} value={f.outcome} onChange={set("outcome")}>
            <option value="">all</option><option value="win">win (net R above 0)</option><option value="loss">loss</option><option value="open">open</option>
          </select></label>
        <label className="flex flex-col gap-1"><span className="label text-ink-dim">Filled from</span>
          <input type="date" className={field} value={f.start} onChange={set("start")} /></label>
        <label className="flex flex-col gap-1"><span className="label text-ink-dim">Filled to</span>
          <input type="date" className={field} value={f.end} onChange={set("end")} /></label>
        {active && <Button type="button" className="self-end" onClick={() => { setF({ screener: "", outcome: "", symbol: "", start: "", end: "" }); setShown(PAGE); }}>Clear filters</Button>}
        <p className="num col-span-2 self-end text-ink-dim md:ml-auto" aria-live="polite">{trades.data ? `${rows.length} trades` : ""}</p>
      </form>

      {trades.error && <ErrorState error={trades.error} />}
      {trades.loading && <Skeleton rows={12} />}
      {trades.data && !rows.length && (
        active
          ? <Empty title="No trade matches these filters.">Clear a filter or switch exit mode.</Empty>
          : <Empty title={`No trades in mode ${mode}.`}>backtest_trades.csv is missing or has no rows for this mode. Run <Cmd>uv run python backtest.py</Cmd> in services/eod-bot.</Empty>
      )}
      {rows.length > 0 && (
        <>
          <Table aria-label="Simulated trades">
            <thead>
              <tr>
                {COLS.map((c) => (
                  <Th key={c.key} num={c.num} aria-sort={sort.key === c.key ? (sort.asc ? "ascending" : "descending") : "none"} className="p-0">
                    <button type="button" className={`label flex h-9 w-full items-center gap-1 px-3 hover:text-ink ${c.num ? "justify-end" : ""} ${sort.key === c.key ? "text-ink" : ""}`}
                      onClick={() => setSort({ key: c.key, asc: sort.key === c.key ? !sort.asc : false })}>
                      {c.label}<span aria-hidden>{sort.key === c.key ? (sort.asc ? "↑" : "↓") : ""}</span>
                    </button>
                  </Th>
                ))}
                <Th>Detail</Th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, shown).map((t) => (
                <tr key={`${t.symbol}-${t.screener}-${t.signal}`}>
                  <Td><SymbolLink symbol={t.symbol} /></Td>
                  <Td num><R value={t.net_r} /></Td>
                  <Td><Why why={t.why} r={t.net_r} /></Td>
                  <Td>{t.screener}</Td>
                  <Td><DayLink date={t.signal} /></Td>
                  <Td><DayLink date={t.fill} /></Td>
                  <Td><DayLink date={t.exit_date} /></Td>
                  <Td num>{t.hold}</Td>
                  <Td num>{fmtPct(t.sl_pct)}</Td>
                  <Td num>{fmtRank(t.rs_rank)}</Td>
                  <Td><Link href={href(tradeHref(t))} className="link" data-tap>Chart <span className="sr-only">for {t.symbol}, entry {fmtPx(t.entry)}</span></Link></Td>
                </tr>
              ))}
            </tbody>
          </Table>
          {rows.length > shown && <Button className="mt-4" onClick={() => setShown(shown + PAGE)}>Show {Math.min(PAGE, rows.length - shown)} more of {rows.length}</Button>}
        </>
      )}
    </>
  );
}
