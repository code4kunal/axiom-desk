"use client";
import { useEffect, useState } from "react";
import { Stamp, SymbolLink } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { Table, Td, Th } from "@/components/ui/table";
import { type LiveRow, type Timing, type Top10, type TopLive, type Value, useApi } from "@/lib/api";
import { DASH, fmtPct, fmtPx, fmtRank } from "@/lib/fmt";

const POLL_MS = 30_000;

// The word carries the state; tone only repeats it (DESIGN: state never by colour alone).
const LEG_TONE: Record<string, string> = { pending: "text-ink-dim", triggered: "text-c-up", target: "text-c-up", stopped: "text-c-down", skipped: "text-ink-dim" };

const LIVE_LINE: Record<TopLive["state"], string> = {
  open: "Market open, Dhan LTP",
  closed: "Market closed: no LTP. Triggers resume 09:15 IST",
  stale: "Market open, but this batch is for another session: run bot.py screen",
  no_creds: "No Dhan credentials in the API's environment: no LTP",
  error: "Dhan error: no LTP this poll",
  empty: "Nothing to watch",
};

function useLive(on: boolean): { data?: TopLive; error?: string } {
  const [s, set] = useState<{ data?: TopLive; error?: string }>({});
  useEffect(() => {
    if (!on) return;
    let ctl = new AbortController();
    const poll = () => {
      ctl.abort();
      ctl = new AbortController();
      fetch("/api/top10/live", { signal: ctl.signal, cache: "no-store" })
        .then(async (r) => (r.ok ? set({ data: (await r.json()) as TopLive }) : set((p) => ({ ...p, error: `${r.status}: ${r.statusText}` }))))
        .catch((e: unknown) => { if (!ctl.signal.aborted) set((p) => ({ ...p, error: String(e) })); });
    };
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => { clearInterval(id); ctl.abort(); };
  }, [on]);
  return s;
}

function SwitchNote({ t }: { t: Timing }) {
  const nums = `Nifty ${fmtPct(t.nifty_ext50 ?? null)} vs its 50-day average · 20-day average ${t.nifty_sma20_up ? "rising" : "not rising"} · T2108 ${t.t2108?.toFixed(1) ?? DASH}% (needs ≥ 40%)`;
  const universe = t.funds_excluded === false ? " Funds could not be excluded (market.duckdb locked), so T2108 may differ from the backtest's." : "";
  if (t.ok) return <p className="num mb-3 whitespace-normal text-ink-dim">Market switch ON at the {t.asof} close: {nums}.{universe}</p>;
  return (
    <div className="mb-4 rounded-2 border-2 border-c-down-mark px-4 py-3" role="note" aria-label="Market switch off">
      <p className="label text-c-down">Market switch OFF</p>
      <p className="mt-1 font-medium text-ink">The backtested books skip new entries on a close like {t.asof ?? "this one"}{t.why ? `: ${t.why}` : ""}.</p>
      <p className="num mt-1 whitespace-normal text-ink-dim">{nums}.{universe} The list stays visible as a watchlist.</p>
    </div>
  );
}

function Leg({ leg, label, levels }: { leg: { status: string; entry: number; stop: number } | null | undefined; label: string; levels?: boolean }) {
  if (!leg) return <span className="text-ink-dim">{DASH}</span>;
  return (
    <span className="whitespace-nowrap">
      <Stamp tone={LEG_TONE[leg.status] ?? "text-ink"} title={`${label}: ${leg.status}`}>{leg.status}</Stamp>
      {levels && <span className="num ml-2 text-caption text-ink-dim">E {fmtPx(leg.entry)} · SL {fmtPx(leg.stop)}</span>}
    </span>
  );
}

function StrongStart({ r, open }: { r: LiveRow | undefined; open: boolean }) {
  const ss = r?.strong_start;
  if (!ss) return <span className="text-caption text-ink-dim">{open ? "waits for the 09:20 candle" : DASH}</span>;
  if (!ss.ok || !ss.row) return <span className="text-caption text-ink-dim" title={ss.reason}><Stamp>no</Stamp> <span className="whitespace-normal">{ss.reason}</span></span>;
  return <Leg leg={ss.row} label="Strong start" levels />;
}

const x1 = (n: number | null) => (n == null ? DASH : n.toFixed(1));

// The word carries the verdict; numbers say why. Unknown is never shown as a pass.
function ValueCell({ v }: { v: Value | null }) {
  if (!v) return <span className="text-caption text-ink-dim">not fetched</span>;
  const why = `P/E ${x1(v.pe_now)} vs own median ${x1(v.pe_median)} · P/B ${x1(v.pb_now)} vs ${x1(v.pb_median)} · EPS ${v.eps_at_peak ? "at" : "below"} its peak`;
  return (
    <span className="whitespace-nowrap" title={why}>
      <Stamp tone={v.ok ? "text-c-up" : "text-ink-dim"}>{v.ok ? "value" : "rich"}</Stamp>{" "}
      <span className="num ml-1 text-caption text-ink-dim">P/E {v.pe_now == null ? DASH : Math.round(v.pe_now)}/{v.pe_median == null ? DASH : Math.round(v.pe_median)}</span>
    </span>
  );
}

function exportTxt(tv: string, date: string) {
  const url = URL.createObjectURL(new Blob([tv + "\n"], { type: "text/plain" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `top10-${date}.txt` });
  a.click();
  URL.revokeObjectURL(url);
}

export function Top10Section({ n }: { n: string }) {
  const top = useApi<Top10>("/top10");
  const live = useLive(Boolean(top.data?.rows.length));
  const [copied, setCopied] = useState<string | null>(null);
  useEffect(() => {
    if (!copied) return;
    const id = setTimeout(() => setCopied(null), 2500);
    return () => clearTimeout(id);
  }, [copied]);

  const d = top.data;
  const byLive = new Map(live.data?.rows.map((r) => [r.symbol, r]));
  const open = live.data?.state === "open";
  const fired = live.data?.rows.filter((r) => r.buy_stop.status === "triggered" || r.strong_start?.row?.status === "triggered").length ?? 0;
  const copy = () => {
    if (!d) return;
    navigator.clipboard.writeText(d.tv).then(() => setCopied(`Copied ${d.rows.length} tickers for TradingView`), () => setCopied("Copy blocked by the browser: use Download .txt"));
  };

  return (
    <Section n={n} title={d?.for_date ? `Top 10 for ${d.for_date}` : "Top 10 for the next session"} note={d?.asof ? `from ${d.source}, screened on the ${d.asof} close · ${d.batch} setups in the batch` : undefined} id="top10">
      {top.error && <ErrorState error={top.error} />}
      {top.loading && <Skeleton rows={10} />}
      {d && !d.rows.length && !d.batch && (
        <Empty title="No setups in watchlist.db.">
          The next session&apos;s list is written after the close by <Cmd>uv run python bot.py screen</Cmd> in services/eod-bot.
        </Empty>
      )}
      {d && !d.rows.length && d.batch > 0 && d.filter && (
        <Empty title={`None of ${d.batch} setups passed the filter.`}>
          {d.filter.edge ? `${d.filter.edge} ${d.filter.edge === 1 ? "is an episodic pivot or GARP stock" : "are episodic pivots or GARP stocks"}, but none has a stop within ${fmtPct(d.filter.max_stop, 0)} of the entry.` : "None is an episodic pivot or a GARP stock."} No trade is a valid outcome.
        </Empty>
      )}
      {d && d.rows.length > 0 && (
        <>
          {d.timing && <SwitchNote t={d.timing} />}
          <p className="mb-3 max-w-[75ch] whitespace-normal text-ink-dim">
            A watchlist, not a recommendation. Only setups that made money in the backtest are kept: episodic pivots (about +3.7% a trade with the market switch on) and GARP stocks (about +3.0%), with a stop at most {fmtPct(d.filter?.max_stop ?? 0.08, 0)} below the entry.{" "}
            {d.filter && <strong className="font-medium text-ink">{d.filter.kept} of {d.batch} setups kept.</strong>}
            {" "}Episodic pivots rank first, then by screeners agreeing in 14 days and mean RS (1 week, 1 month, 3 months).
          </p>
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
            <Button variant="primary" onClick={copy}>{copied?.startsWith("Copied") ? "Copied" : "Copy TradingView list"}</Button>
            <Button onClick={() => d.for_date && exportTxt(d.tv, d.for_date)}>Download .txt</Button>
            <p className="num min-w-0 whitespace-normal text-caption text-ink-dim" role="status" aria-atomic="true">
              {copied ?? (live.error ? `Live poll failed: ${live.error}` : live.data ? `${LIVE_LINE[live.data.state]}${live.data.error ? ` (${live.data.error})` : ""} · ${open ? `${fired} of ${d.rows.length} triggered · ` : ""}checked ${live.data.polled.slice(11, 19)} IST, every 30 s` : "Checking live triggers…")}
            </p>
          </div>
          <Table aria-label={`Top 10 setups for ${d.for_date}`}>
            <thead>
              <tr><Th>Symbol</Th><Th>Buy-stop</Th><Th num>LTP</Th><Th>Strong start</Th><Th num>Entry</Th><Th num>Stop</Th><Th num>Target</Th><Th num>Risk</Th><Th num>RS</Th><Th num>Agree</Th><Th>Value</Th><Th>Screener</Th><Th>Why it is here</Th></tr>
            </thead>
            <tbody>
              {d.rows.map((r) => {
                const l = byLive.get(r.symbol);
                return (
                  <tr key={r.symbol}>
                    <Td><span className="num mr-2 text-ink-dim">{String(r.rank).padStart(2, "0")}</span><SymbolLink symbol={r.symbol} /></Td>
                    <Td><Leg leg={l?.buy_stop ?? r} label="Buy-stop" /></Td>
                    <Td num>{l?.ltp != null ? fmtPx(l.ltp) : DASH}</Td>
                    <Td><StrongStart r={l} open={open} /></Td>
                    <Td num>{fmtPx(r.entry)}</Td>
                    <Td num>{fmtPx(r.stop)}</Td>
                    <Td num>{fmtPx(r.target)}</Td>
                    <Td num>{fmtPct(1 - r.stop / r.entry)}</Td>
                    <Td num title={`1w ${fmtRank(r.rs_5)} · 1m ${fmtRank(r.rs_21)} · 3m ${fmtRank(r.rs_rank)}`}>{fmtRank(r.rs)}</Td>
                    <Td num>{r.confluence}</Td>
                    <Td><ValueCell v={r.value} /></Td>
                    <Td>{r.ep ? <Stamp tone="text-c-magnet" title="Episodic pivot: positive net R in the backtest">EP</Stamp> : r.garp ? <Stamp tone="text-c-up" title={`GARP, FY ending ${r.fy_end}: net income and revenue up over 15%, ROE over 15%, PEG ${r.peg?.toFixed(1)}`}>GARP</Stamp> : null} <span className="num">{r.screener}</span></Td>
                    <Td className="min-w-[64ch] whitespace-normal text-caption text-ink-dim">{r.reason}</Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          <p className="mt-2 max-w-[75ch] whitespace-normal text-caption text-ink-dim">
            Buy-stop: triggered once LTP reaches the entry, as <Cmd>bot.py watch</Cmd> does. Strong start: after the first 5-minute candle, a minor gap up, a green candle and high relative volume move the entry to that candle&apos;s high (<Cmd>bot.py strongstart</Cmd>). Both are read-only; this page places no orders.
            {" "}Value: <Cmd>fundamentals.py</Cmd> snapshot{d.value_asof ? ` of ${d.value_asof}` : ""}. &quot;value&quot; = EPS at its peak and P/E, P/B under the stock&apos;s own ~4-year median; &quot;rich&quot; = not all three. Never backtested, so information only.
            {" "}GARP: <Cmd>garp.py</Cmd> yearly statements{d.filter?.garp_asof ? ` fetched ${d.filter.garp_asof}` : " (not fetched: run garp.py fetch)"}, a year counted 60 days after it ends; net income and revenue up over 15%, PEG 0-2, ROE over 15%, market cap over ₹1,000 crore. Backtested on Jun 2024-Nov 2026 only.
          </p>
        </>
      )}
    </Section>
  );
}
