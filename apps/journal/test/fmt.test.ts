import assert from "node:assert/strict";
import { test } from "node:test";
import { addDays, alpha, annotate, dir, fmtR, stepWeekday } from "../src/lib/fmt.ts";

test("R always prints its sign", () => {
  assert.equal(fmtR(2.414), "+2.41R");
  assert.equal(fmtR(-1), "−1.00R");
  assert.equal(fmtR(-0.001), "+0.00R");
  assert.equal(fmtR(null), "–");
  assert.equal(dir(-0.2), "down");
  assert.equal(dir(0.001), "flat");
});

test("dates", () => {
  assert.equal(addDays("2026-03-01", -1), "2026-02-28");
  assert.equal(stepWeekday("2026-11-27", 1), "2026-11-30"); // Friday -> Monday
  assert.equal(stepWeekday("2026-11-30", -1), "2026-11-27");
});

test("rule annotation attaches known feature values only", () => {
  const out = annotate("rvol >= 0.25 and flag_ok", { rvol: 0.41, flag_ok: null });
  assert.deepEqual(out.find((t) => t.text === "rvol"), { text: "rvol", value: 0.41 });
  assert.deepEqual(out.find((t) => t.text === "flag_ok"), { text: "flag_ok" });
  assert.equal(out.map((t) => t.text).join(""), "rvol >= 0.25 and flag_ok");
});

test("alpha", () => assert.equal(alpha("#1e9a4a", 0.45), "rgba(30, 154, 74, 0.45)"));
