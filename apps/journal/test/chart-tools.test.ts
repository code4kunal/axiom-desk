import assert from "node:assert/strict";
import { test } from "node:test";
import { parse } from "../src/lib/drawings.ts";
import { bucket, resample, snap } from "../src/lib/timeframe.ts";

const bar = (date: string, o: number, h: number, l: number, c: number, v = 1) => ({ date, open: o, high: h, low: l, close: c, volume: v });

test("weekly bucket is the Monday of the week, across a month edge", () => {
  assert.equal(bucket("2024-06-12", "W"), "2024-06-10"); // Wed
  assert.equal(bucket("2024-06-10", "W"), "2024-06-10"); // Mon
  assert.equal(bucket("2024-06-16", "W"), "2024-06-10"); // Sun
  assert.equal(bucket("2024-10-02", "W"), "2024-09-30");
  assert.equal(bucket("2024-06-12", "M"), "2024-06-01");
});

test("hourly bucket follows NSE hours from 09:15", () => {
  assert.equal(bucket("2024-06-12T09:15:00+05:30", "1h"), "2024-06-12T09:15:00+05:30");
  assert.equal(bucket("2024-06-12T10:00:00+05:30", "1h"), "2024-06-12T09:15:00+05:30");
  assert.equal(bucket("2024-06-12T10:15:00+05:30", "1h"), "2024-06-12T10:15:00+05:30");
  assert.equal(bucket("2024-06-12T15:15:00+05:30", "1h"), "2024-06-12T15:15:00+05:30");
});

test("resample keeps first open, last close, extreme high/low, summed volume", () => {
  const w = resample([bar("2024-06-10", 10, 12, 9, 11, 5), bar("2024-06-12", 11, 15, 10, 14, 7), bar("2024-06-17", 14, 14, 13, 13, 2)], "W");
  assert.deepEqual(w, [bar("2024-06-10", 10, 15, 9, 14, 12), bar("2024-06-17", 14, 14, 13, 13, 2)]);
  const input = [bar("2024-06-10", 1, 2, 0, 1)];
  resample(input, "W");
  assert.equal(input[0]!.date, "2024-06-10"); // input not mutated
});

test("snap picks the nearest key at or before, else the first", () => {
  const keys = ["2024-06-10", "2024-06-17", "2024-06-24"];
  assert.equal(snap(keys, "2024-06-17"), "2024-06-17");
  assert.equal(snap(keys, "2024-06-19"), "2024-06-17");
  assert.equal(snap(keys, "2024-06-01"), "2024-06-10");
  assert.equal(snap(keys, "2024-07-30"), "2024-06-24");
  assert.equal(snap([], "2024-06-01"), undefined);
});

test("stored drawings: malformed entries are dropped, not thrown", () => {
  const ok = { id: "a", kind: "hline", price: 101.5 };
  const note = { id: "b", kind: "note", at: { date: "2024-06-12", price: 99 }, text: "gap held" };
  const raw = JSON.stringify([ok, note, { id: "c", kind: "trend", a: { date: "x" } }, { kind: "hline", price: 1 }, null]);
  assert.deepEqual(parse(raw), [ok, note]);
  assert.deepEqual(parse("{not json"), []);
  assert.deepEqual(parse(null), []);
});
