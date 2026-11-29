"use client";
import { SymbolLink, Stamp } from "@/components/bits";
import { PageHead } from "@/components/shell";
import { Cmd, Empty, ErrorState, Section, Skeleton } from "@/components/ui/state";
import { Table, Td, Th } from "@/components/ui/table";
import { useApi } from "@/lib/api";
import { fmtPx } from "@/lib/fmt";

type Pos = {
  id: number; symbol: string; source: string; state: string; opened: string; qty: number; avg_price: number;
  init_stop: number | null; stop: number | null; half_done: number; gtt_id: string | null; closed: string | null; r_realised: number | null;
};
type Act = { id: number; ts: string; position_id: number; kind: string; mode: string; status: string; payload: Record<string, unknown> };
type Live = { positions: Pos[]; actions: Act[]; synced: number | null };

// State never rests on hue alone: the word is always shown.
const STATE_TONE: Record<string, string> = { managed: "text-c-up", unmanaged: "text-c-magnet", override: "text-c-down", closed: "text-ink-dim" };

export default function LivePage() {
  const d = useApi<Live>("/live");
  const sym = new Map(d.data?.positions.map((p) => [p.id, p.symbol]));
  const open = d.data?.positions.filter((p) => p.state !== "closed") ?? [];
  const closed = d.data?.positions.filter((p) => p.state === "closed") ?? [];
  return (
    <>
      <PageHead title="Live">
        Positions synced from Dhan, bought by the bot or by hand, and managed with the backtested exits: stop, half at +2R, then the 10-session-low trail.
        Paper unless <span className="num text-ink">DHAN_LIVE=1</span> and <span className="num text-ink">--live</span>.
      </PageHead>
      {d.error && <ErrorState error={d.error} />}
      {d.loading && <Skeleton rows={6} />}
      {d.data && (
        <>
          <Section n="01" title="Open positions" note={d.data.synced ? `live.db written ${new Date(d.data.synced * 1000).toLocaleString("en-IN", { hour12: false })}` : "never synced"}>
            {open.length ? (
              <Table aria-label="Open positions">
                <thead>
                  <tr><Th>Symbol</Th><Th>State</Th><Th>Source</Th><Th>Opened</Th><Th num>Qty</Th><Th num>Avg</Th><Th num>R anchor</Th><Th num>Stop now</Th><Th>Half sold</Th><Th>GTT</Th></tr>
                </thead>
                <tbody>
                  {open.map((p) => (
                    <tr key={p.id}>
                      <Td><SymbolLink symbol={p.symbol} /></Td>
                      <Td><Stamp tone={STATE_TONE[p.state] ?? "text-ink"}>{p.state}</Stamp></Td>
                      <Td>{p.source}</Td>
                      <Td className="num">{p.opened}</Td>
                      <Td num>{p.qty}</Td>
                      <Td num>{fmtPx(p.avg_price)}</Td>
                      <Td num>{fmtPx(p.init_stop)}</Td>
                      <Td num>{fmtPx(p.stop)}</Td>
                      <Td>{p.half_done ? "yes" : "no"}</Td>
                      <Td className="num">{p.gtt_id ?? "none (paper)"}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty title="No open positions in live.db.">
                Buy in Dhan, then run <Cmd>uv run python bot.py live-sync</Cmd>. A manual buy arrives unmanaged; give it a stop with{" "}
                <Cmd>bot.py adopt SYMBOL --stop PRICE</Cmd>, or the manager defaults to the fill-day low (at most 8% under your average) after one session.
              </Empty>
            )}
          </Section>

          <Section n="02" title="Manager log" note="every intended change, paper or live, newest first">
            {d.data.actions.length ? (
              <Table aria-label="Manager actions">
                <thead>
                  <tr><Th>When</Th><Th>Symbol</Th><Th>Action</Th><Th>Mode</Th><Th>Status</Th><Th>Detail</Th></tr>
                </thead>
                <tbody>
                  {d.data.actions.map((a) => (
                    <tr key={a.id}>
                      <Td className="num">{a.ts.replace("T", " ")}</Td>
                      <Td>{sym.get(a.position_id) ?? a.position_id}</Td>
                      <Td>{a.kind.replace("_", " ")}</Td>
                      <Td>{a.mode}</Td>
                      <Td>{a.status}</Td>
                      <Td className="whitespace-normal">{detail(a)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty title="The manager has not run.">Run <Cmd>uv run python bot.py live-manage</Cmd> after the EOD bars land (about 16:30 IST).</Empty>
            )}
          </Section>

          {closed.length > 0 && (
            <Section n="03" title="Closed" note="realised R against the R anchor">
              <Table aria-label="Closed positions">
                <thead><tr><Th>Symbol</Th><Th>Source</Th><Th>Opened</Th><Th>Closed</Th><Th num>Avg</Th><Th num>R</Th></tr></thead>
                <tbody>
                  {closed.map((p) => (
                    <tr key={p.id}>
                      <Td><SymbolLink symbol={p.symbol} /></Td><Td>{p.source}</Td><Td className="num">{p.opened}</Td><Td className="num">{p.closed}</Td>
                      <Td num>{fmtPx(p.avg_price)}</Td><Td num>{p.r_realised === null ? "–" : `${p.r_realised >= 0 ? "+" : "−"}${Math.abs(p.r_realised).toFixed(2)}R`}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Section>
          )}
        </>
      )}
    </>
  );
}

function detail(a: Act): string {
  const p = a.payload;
  if (a.kind === "alert") return String(p.reason ?? "");
  const trig = p.trigger_Price ?? p.trigger_price;
  return `${p.order_flag ?? ""} stop ${trig ?? "?"}${p.price1 ? `, half target ${p.price1} x${p.quantity1}` : ""} for ${p.quantity ?? "?"}`;
}
