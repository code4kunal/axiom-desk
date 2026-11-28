// Numbers cut, never count up. R always prints its sign (U+2212 for minus) so colour is never the only cue.
type N = number | null | undefined;
const ok = (x: N): x is number => typeof x === "number" && Number.isFinite(x);

export const DASH = "–";

export function fmtR(x: N): string {
  if (!ok(x)) return DASH;
  const v = Math.abs(x) < 0.005 ? 0 : x;
  return `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(2)}R`;
}

/** up | down | flat, for the glyph and the colour class. */
export function dir(x: N): "up" | "down" | "flat" {
  if (!ok(x) || Math.abs(x) < 0.005) return "flat";
  return x > 0 ? "up" : "down";
}

export const fmtPx = (x: N) => (ok(x) ? x.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : DASH);
/** 0.0682 -> "6.8%" */
export const fmtPct = (x: N, d = 1) => (ok(x) ? `${(x * 100).toFixed(d)}%` : DASH);
/** RS percentile 0-1 -> "96" */
export const fmtRank = (x: N) => (ok(x) ? String(Math.round(x * 100)) : DASH);
export const fmtNum = (x: N, d = 2) => (ok(x) ? x.toFixed(d) : DASH);

/** Shift an ISO date by whole calendar days. */
export function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** Next weekday in a direction: the fallback when /api/days has no session list. */
export function stepWeekday(iso: string, by: 1 | -1): string {
  let d = addDays(iso, by);
  while ([0, 6].includes(new Date(`${d}T00:00:00Z`).getUTCDay())) d = addDays(d, by);
  return d;
}

/** Tokens of a screener rule with the row's known values attached: "rvol >= 0.25" -> rvol carries 0.41. */
export function annotate(rule: string, row: Record<string, unknown>): { text: string; value?: number }[] {
  return rule.split(/([A-Za-z_][A-Za-z0-9_]*)/).filter(Boolean).map((text) => {
    const v = row[text];
    return typeof v === "number" && Number.isFinite(v) ? { text, value: v } : { text };
  });
}

/** "#1e9a4a" + 0.45 -> rgba(); lightweight-charts takes no CSS variables or color-mix. */
export function alpha(hex: string, a: number): string {
  const h = hex.trim().replace("#", "");
  const n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}
