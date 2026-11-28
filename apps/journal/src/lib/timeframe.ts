import type { Bar } from "./api.ts";

export type Tf = "15m" | "1h" | "D" | "W" | "M";
export const DAILY_TFS: Tf[] = ["D", "W", "M"];
export const INTRADAY_TFS: Tf[] = ["15m", "1h"];

const isIntraday = (date: string) => date.length > 10;

/** Bucket key a bar date falls in. Daily dates are YYYY-MM-DD; 15m dates are ISO with +05:30.
 *  W = Monday of the ISO week, M = first of the month, 1h = NSE hours from 09:15 (09:15, 10:15 ..). */
export function bucket(date: string, tf: Tf): string {
  if (tf === "D" || tf === "15m") return date;
  if (tf === "M") return `${date.slice(0, 7)}-01`;
  if (tf === "W") {
    const d = new Date(`${date.slice(0, 10)}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
    return d.toISOString().slice(0, 10);
  }
  if (!isIntraday(date)) return date;
  const m = Number(date.slice(11, 13)) * 60 + Number(date.slice(14, 16)) - 555; // minutes since 09:15
  const t = Math.floor(m / 60) * 60 + 555;
  const hh = String(Math.floor(t / 60)).padStart(2, "0");
  const mm = String(t % 60).padStart(2, "0");
  return `${date.slice(0, 11)}${hh}:${mm}:00${date.slice(19)}`;
}

/** OHLCV aggregated into `tf` buckets; bars must be in date order. */
export function resample(bars: Bar[], tf: Tf): Bar[] {
  if (tf === "D" || tf === "15m") return bars;
  const out: Bar[] = [];
  for (const b of bars) {
    const k = bucket(b.date, tf);
    const last = out[out.length - 1];
    if (last?.date === k) {
      last.high = Math.max(last.high, b.high);
      last.low = Math.min(last.low, b.low);
      last.close = b.close;
      last.volume += b.volume;
    } else out.push({ ...b, date: k });
  }
  return out;
}

/** The key in sorted `keys` nearest to `key` (a drawing made on another timeframe, or on a holiday). */
export function snap(keys: string[], key: string): string | undefined {
  if (!keys.length) return undefined;
  let lo = 0;
  let hi = keys.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (keys[mid]! < key) lo = mid + 1;
    else hi = mid;
  }
  return keys[lo]! > key && lo > 0 ? keys[lo - 1] : keys[lo];
}
