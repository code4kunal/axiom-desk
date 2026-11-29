"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { THEME_KEY } from "./theme";

// Shapes from services/eod-bot/journal_api.py. Feature columns may be null or absent in older files.

export type Screener = { name: string; when: string; entry: string; stop: string; target: string; params: Record<string, unknown> };
export type Meta = {
  screeners: Screener[];
  modes: string[];
  first: string | null;
  last: string | null;
  playbook: { rule?: Record<string, unknown>; train_lcb?: number; asof?: string } | null;
  files: Record<"hits" | "trades" | "intraday", number | null>;
  cost_round_trip: number;
};
export type DayRow = { date: string; hits: number; screeners: number; entered: number; exited: number; net_r: number };
export type Hit = {
  date: string;
  symbol: string;
  screener: string;
  entry: number | null;
  stop: number | null;
  target: number | null;
  close: number | null;
  rs_rank: number | null;
  rs_21: number | null;
  rs_5: number | null;
  sl_pct?: number | null;
  confluence?: number;
} & Record<string, unknown>;
export type Trade = {
  symbol: string;
  screener: string;
  mode: string;
  signal: string;
  fill: string;
  exit_date: string;
  hold: number;
  sl_pct: number | null;
  entry: number;
  exit: number | null;
  stop: number | null;
  target: number | null;
  r: number | null;
  net_r: number | null;
  open: boolean;
  why: string;
  rs_rank?: number | null;
  rs_21?: number | null;
  rs_5?: number | null;
  exposure?: number | null;
  t2108?: number | null;
  ratio10?: number | null;
  nifty_ext50?: number | null;
} & Record<string, unknown>;
export type Intraday = {
  variant: string;
  symbol: string;
  screener: string;
  signal: string;
  day: string;
  gap: number | null;
  rvol: number | null;
  sl_pct: number | null;
  mode: string;
  status: string;
  reason: string | null;
  entry: number | null;
  exit: number | null;
  r: number | null;
  why: string | null;
  open: boolean | null;
};
export type Day = { date: string; hits: Hit[]; entered: Trade[]; exited: Trade[]; holding: Trade[]; intraday: Intraday[] };
export type SymbolData = { symbol: string; hits: Hit[]; trades: Trade[]; intraday: Intraday[] };
export type Bar = { date: string; open: number; high: number; low: number; close: number; volume: number };
export type Book = {
  name: string; books: string[]; slots: number; start?: string; end?: string; trades?: number; skipped?: number; signals?: number;
  max_dd?: number; cagr?: number; nifty_cagr?: number | null; curve: { date: string; value: number }[]; nifty: { date: string; value: number }[];
};
export type Stats = {
  by_screener: { screener: string; trades: number; win_pct: number; mean_r: number; total_r: number; avg_hold: number }[];
  all?: { trades: number; win_pct: number; mean_r: number; total_r: number; avg_hold: number }[];
  open?: number;
  equity: { exit_date: string; symbol: string; net_r: number; cum_r: number }[];
  exits: { why: string; n: number; mean_r: number }[];
};

export const MODES = ["3r", "trail", "trail_long", "be", "ema", "confirm"];

export type Loaded<T> = { data?: T; error?: string; loading: boolean };

/** GET through the same-origin rewrite. A null path skips the request. Errors carry the API's `detail`. */
export function useApi<T>(path: string | null): Loaded<T> {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path: null });
  useEffect(() => {
    if (!path) return;
    const ctl = new AbortController();
    fetch(`/api${path}`, { signal: ctl.signal, cache: "no-store" })
      .then(async (r) => {
        if (r.ok) return setState({ path, data: (await r.json()) as T });
        const body: unknown = await r.json().catch(() => null);
        const detail = body && typeof body === "object" && "detail" in body ? String(body.detail) : r.statusText;
        setState({ path, error: r.status >= 500 && !detail ? "journal API is not reachable on 127.0.0.1:8765" : `${r.status}: ${detail}` });
      })
      .catch((e: unknown) => {
        if (!ctl.signal.aborted) setState({ path, error: `journal API is not reachable on 127.0.0.1:8765 (${String(e)})` });
      });
    return () => ctl.abort();
  }, [path]);
  if (!path) return { loading: false };
  // A response for an older path is stale: show loading, not the previous symbol's rows.
  return state.path === path ? { data: state.data, error: state.error, loading: false } : { loading: true };
}

/** The exit mode is global and lives in ?mode=. */
export function useMode(): string {
  return useSearchParams().get("mode") ?? "3r";
}

/** Internal href that keeps ?mode=. */
export function useHref(): (path: string, extra?: Record<string, string>) => string {
  const mode = useMode();
  return useCallback(
    (path, extra) => {
      const q = new URLSearchParams(extra);
      if (mode !== "3r") q.set("mode", mode);
      const s = q.toString();
      return s ? `${path}?${s}` : path;
    },
    [mode],
  );
}

/** Set or clear query params on the current route without a scroll jump. */
export function useSetQuery(): (patch: Record<string, string | null>) => void {
  const router = useRouter();
  const pathname = usePathname();
  const sp = useSearchParams();
  return useCallback(
    (patch) => {
      const q = new URLSearchParams(sp);
      for (const [k, v] of Object.entries(patch)) if (v === null || v === "") q.delete(k); else q.set(k, v);
      const s = q.toString();
      router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
    },
    [router, pathname, sp],
  );
}

export const tradeHref = (t: Pick<Trade, "symbol" | "screener" | "mode" | "signal">) =>
  `/trade/${encodeURIComponent(t.symbol)}/${t.screener}/${t.mode}/${t.signal}`;

// Theme: data-theme on <html> is the store; charts subscribe so they can re-read the CSS variables.
function subscribeTheme(cb: () => void) {
  const o = new MutationObserver(cb);
  o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => o.disconnect();
}
export function useTheme(): "light" | "dark" {
  return useSyncExternalStore(subscribeTheme, () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"), () => "light");
}
export function setTheme(t: "light" | "dark") {
  document.documentElement.dataset.theme = t;
  try {
    localStorage.setItem(THEME_KEY, t);
  } catch {
    // Storage blocked: the choice lasts for this page only.
  }
}

// /api/top10 and /api/top10/live (journal_api.py; top10.py holds the rules).
export type TopRow = {
  rank: number; symbol: string; screener: string; side: string; entry: number; stop: number; target: number; status: string; note: string | null;
  rs: number | null; rs_5: number | null; rs_21: number | null; rs_rank: number | null; confluence: number; ep: boolean; also: string[]; reason: string;
  value: Value | null;
  // garp.py, point in time: latest fiscal year public 60 days after its end. null = no statements.
  garp: boolean | null; ni_g: number | null; rev_g: number | null; roe: number | null; peg: number | null; fy_end: string | null;
};
// top10.select: EP or GARP, stop no wider than max_stop. Counts are setups (a symbol can have several).
export type TopFilter = { batch: number; edge: number; kept: number; max_stop: number; garp_asof: string | null };
// fundamentals.py's value check: EPS at a peak and P/E, P/B under their own ~4-year median. A dated snapshot, never backtested.
export type Value = { ok: boolean; pe_now: number | null; pe_median: number | null; pb_now: number | null; pb_median: number | null; eps_at_peak: boolean };
export type Timing = { ok: boolean | null; why?: string; asof?: string; nifty_ext50?: number; nifty_sma20_up?: number; t2108?: number; funds_excluded?: boolean };
export type Top10 = { source: string; batch: number; for_date: string | null; asof: string | null; timing: Timing | null; ep_in_batch: number; rows: TopRow[]; tv: string; value_asof: string | null; filter?: TopFilter };
export type Leg = { symbol: string; entry: number; stop: number; target: number; status: string; ltp?: number };
export type LiveRow = { symbol: string; ltp: number | null; buy_stop: Leg; strong_start: { ok: boolean; reason: string; row?: Leg | null } | null };
export type TopLive = { state: "open" | "closed" | "stale" | "no_creds" | "error" | "empty"; for_date: string | null; polled: string; error?: string; rows: LiveRow[] };
