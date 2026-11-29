// Interaction checks against the dev server on :3100 (API on :8765). Exits non-zero on the first failure.
//   node scripts/ui-check.mjs
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";

const base = "http://localhost:3100";
const api = (p) => fetch(`${base}/api${p}`).then((r) => r.json());
const b = await chromium.launch();
const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
const ok = (m) => console.log(`ok  ${m}`);

// Ledger: a sized account curve with a book picker, not a sum of R.
await page.goto(base + "/", { waitUntil: "networkidle" });
await page.locator("#book option").first().waitFor({ state: "attached" });
const before = await page.locator("dl").first().innerText();
assert.match(before, /book CAGR/i);
const books = await page.locator("#book option").allTextContents();
await page.selectOption("#book", books[0]);
await page.waitForFunction((t) => document.querySelector("dl")?.textContent !== t, before.replace(/\n/g, ""), { timeout: 5000 }).catch(() => {});
await page.locator("canvas").first().waitFor({ timeout: 15000 });
ok(`ledger book picker (${books.length} books), chart painted`);

// Search palette: exact symbol first.
for (const [term, first] of [["IOC", "IOC"], ["LT", "LT"]]) {
  await page.keyboard.press("Escape");
  await page.locator("body").press("/");
  const input = page.getByPlaceholder("NSE symbol, e.g. THELEELA");
  await input.fill(term);
  await page.waitForTimeout(300);
  const opts = (await page.getByRole("dialog").getByRole("listitem").allTextContents()).map((s) => s.trim());
  assert.equal(opts[0], first, `palette "${term}" → ${opts.slice(0, 4)}`);
  ok(`palette "${term}" ranks ${first} first`);
}
await page.keyboard.press("Escape");

// Day page: Prev disabled on the first session, Next on the last.
const meta = await api("/meta");
for (const [d, label] of [[meta.first, "← Prev"], [meta.last, "Next →"]]) {
  await page.goto(`${base}/day/${d}`, { waitUntil: "networkidle" });
  assert.ok(await page.getByRole("button", { name: label }).isDisabled(), `${label} disabled on ${d}`);
  ok(`day ${d}: ${label} disabled`);
}

// Screener: the open hit panel closes when the date moves.
await page.goto(base + "/screener", { waitUntil: "networkidle" });
const open = page.getByRole("button", { name: "Open" }).first();
if (await open.count()) {
  await open.click();
  await page.getByRole("button", { name: "Close" }).first().waitFor();
  await page.locator("body").press("ArrowLeft");
  await page.waitForTimeout(800);
  assert.equal(await page.getByRole("button", { name: "Close" }).count(), 0, "panel reset on date change");
  ok("screener panel resets on ←");
} else ok("screener: no hits on the default date (panel check skipped)");

// Trade chart: timeframes, line / note drawings that persist and delete.
const t = (await api("/trades?mode=3r")).find((x) => !x.open);
await page.goto(`${base}/trade/${encodeURIComponent(t.symbol)}/${t.screener}/${t.mode}/${t.signal}`, { waitUntil: "networkidle" });
await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("journal.drawings.")).forEach((k) => localStorage.removeItem(k)));
await page.reload({ waitUntil: "networkidle" });
const tf = page.getByRole("radiogroup", { name: "Timeframe" }).first();
await tf.getByRole("radio", { name: "Weekly" }).click();
assert.equal(await tf.getByRole("radio", { name: "Weekly" }).getAttribute("aria-checked"), "true");
await tf.getByRole("radio", { name: "Daily" }).click();
ok("timeframe D/W/M toggles");
const chart = page.getByRole("img", { name: /daily candles/ }).first();
const tools = page.getByRole("radiogroup", { name: "Drawing tool" }).first();
// The hint line above the chart appears with the tool, so measure after picking it.
const at = async (fx, fy) => {
  await page.getByRole("status").filter({ hasText: "Esc to stop" }).waitFor(); // tool is live
  await page.waitForTimeout(600); // two canvas clicks inside ~500 ms are a double-click to the chart
  const box = await chart.boundingBox();
  await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
};
await tools.getByRole("radio", { name: "Line" }).click();
await at(0.5, 0.3);
assert.equal(await page.getByRole("list", { name: "Your drawings" }).first().getByRole("listitem").count(), 1, "line drawn");
await tools.getByRole("radio", { name: "Note" }).click();
await at(0.6, 0.4);
await page.getByLabel(/^Note at/).fill("gap held the 15m low");
await page.keyboard.press("Enter");
const list = page.getByRole("list", { name: "Your drawings" }).first();
assert.equal(await list.getByRole("listitem").count(), 2, "line + note drawn");
await page.reload({ waitUntil: "networkidle" });
assert.equal(await page.getByRole("list", { name: "Your drawings" }).first().getByRole("listitem").count(), 2, "drawings persist");
await page.getByRole("button", { name: "Delete note gap held the 15m low" }).first().click();
assert.equal(await page.getByRole("list", { name: "Your drawings" }).first().getByRole("listitem").count(), 1, "note deleted");
await page.getByRole("button", { name: "Undo" }).first().click();
assert.equal(await page.getByRole("list", { name: "Your drawings" }).count(), 0, "undo removes the line");
ok("line + note draw, persist across reload, delete, undo");

// Live: a populated book renders state words, stops and the manager log (API stubbed: the real
// live.db is the user's account and stays untouched).
await page.route("**/api/live", (r) => r.fulfill({ json: {
  synced: 1795900000,
  positions: [
    { id: 1, symbol: "ABC", source: "manual", state: "managed", opened: "2026-11-02", qty: 100, avg_price: 100, init_stop: 95, stop: 98.5, half_done: 0, gtt_id: null, closed: null, r_realised: null },
    { id: 2, symbol: "XYZ", source: "bot", state: "override", opened: "2026-11-03", qty: 40, avg_price: 250, init_stop: 240, stop: 240, half_done: 1, gtt_id: "G9", closed: null, r_realised: null },
    { id: 3, symbol: "OLD", source: "manual", state: "closed", opened: "2026-10-01", qty: 0, avg_price: 50, init_stop: 47, stop: 49, half_done: 1, gtt_id: null, closed: "2026-10-20", r_realised: 1.4 },
  ],
  actions: [{ id: 1, ts: "2026-11-04T16:31:02", position_id: 1, kind: "modify_gtt", mode: "paper", status: "logged", payload: { order_flag: "SINGLE", trigger_price: 98.5, quantity: 100 } }],
} }));
await page.goto(base + "/live", { waitUntil: "networkidle" });
const liveText = (await page.locator("main").innerText()).toLowerCase(); // stamps render uppercase
for (const s of ["managed", "override", "single stop 98.5 for 100", "+1.40r", "xyz"]) assert.ok(liveText.includes(s), `live page shows ${s}`);
await page.setViewportSize({ width: 375, height: 900 });
assert.ok((await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0, "live: no page-level horizontal scroll at 375");
await page.screenshot({ path: "screenshots/live-populated-375-light.png", fullPage: true });
await page.setViewportSize({ width: 1280, height: 900 });
await page.screenshot({ path: "screenshots/live-populated-1280-light.png", fullPage: true });
await page.unroute("**/api/live");
ok("live page: states, stops, log, closed R; no overflow at 375");

assert.deepEqual(errors, [], "no page errors");
ok("no page errors");
await b.close();
