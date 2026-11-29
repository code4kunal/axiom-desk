// Chart annotations, kept per symbol in this browser (localStorage). Dates are bar dates of the
// timeframe they were drawn on; the chart snaps them onto whatever timeframe is showing.
export type Pt = { date: string; price: number };
export type Drawing =
  | { id: string; kind: "hline"; price: number }
  | { id: string; kind: "trend"; a: Pt; b: Pt }
  | { id: string; kind: "note"; at: Pt; text: string };

const PREFIX = "journal.drawings.";

function valid(d: unknown): d is Drawing {
  if (!d || typeof d !== "object") return false;
  const x = d as Record<string, unknown>;
  const pt = (p: unknown) => !!p && typeof (p as Pt).date === "string" && Number.isFinite((p as Pt).price);
  if (typeof x.id !== "string") return false;
  if (x.kind === "hline") return Number.isFinite(x.price);
  if (x.kind === "trend") return pt(x.a) && pt(x.b);
  if (x.kind === "note") return pt(x.at) && typeof x.text === "string";
  return false;
}

/** Stored drawings for `key`; anything malformed (old format, hand-edited) is dropped. */
export function parse(raw: string | null): Drawing[] {
  if (!raw) return [];
  try {
    const v: unknown = JSON.parse(raw);
    return Array.isArray(v) ? v.filter(valid) : [];
  } catch {
    return [];
  }
}

export function load(key: string): Drawing[] {
  try {
    return parse(localStorage.getItem(PREFIX + key));
  } catch {
    return []; // storage blocked: drawings last for this page only
  }
}

export function save(key: string, ds: Drawing[]) {
  try {
    if (ds.length) localStorage.setItem(PREFIX + key, JSON.stringify(ds));
    else localStorage.removeItem(PREFIX + key);
  } catch {
    // Storage blocked or full: the drawings stay on screen until the page closes.
  }
}

export const newId = () => Math.random().toString(36).slice(2, 10);
