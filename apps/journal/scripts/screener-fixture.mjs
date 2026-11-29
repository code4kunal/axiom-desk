// The signals file can be missing while a backtest runs, which leaves /screener on its empty state.
// This renders the hits path against SYNTHETIC /api/days and /api/day rows built from real trades
// (so bars exist), and checks rows, the heat strip, keyboard stepping and the chart panel.
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";

const base = process.env.JOURNAL_URL ?? "http://localhost:3100";
const trades = (await (await fetch(`${base}/api/trades?mode=3r`)).json()).slice(0, 12);
const dates = [...new Set(trades.map((t) => t.signal))].sort();
const hitsOn = (d) => trades.filter((t) => t.signal === d).map((t, i) => ({ ...t, date: d, close: t.entry * 0.99, target: t.entry + 3 * (t.entry - t.stop), "3r_status": "filled", trail_status: "no fill / cancelled", confluence: i === 0 ? 2 : 1 }));
const browser = await chromium.launch();
for (const [width, theme] of [[375, "light"], [768, "dark"], [1280, "light"], [1280, "dark"]]) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme });
  await ctx.addInitScript((t) => localStorage.setItem("journal-theme", t), theme);
  const page = await ctx.newPage();
  // The top-10 section has its own table and checks (ui-check.mjs); empty it so the row counts below see only hits.
  await page.route("**/api/top10*", (r) => r.fulfill({ json: { source: "watchlist.db", batch: 0, for_date: null, asof: null, timing: null, ep_in_batch: 0, rows: [], tv: "" } }));
  await page.route("**/api/days*", (r) => r.fulfill({ json: dates.map((date) => ({ date, hits: hitsOn(date).length, screeners: 1, entered: 0, exited: 0, net_r: 0 })) }));
  await page.route("**/api/day/*", (r) => { const date = new URL(r.request().url()).pathname.split("/").pop(); return r.fulfill({ json: { date, hits: hitsOn(date), entered: [], exited: [], holding: [], intraday: [] } }); });
  await page.goto(`${base}/screener`, { waitUntil: "networkidle" });
  const last = dates.at(-1);
  await page.waitForSelector("tbody tr", { timeout: 8000 }).catch(async () => console.log((await page.locator("main").innerText()).slice(0, 400)));
  assert.equal(await page.locator("tbody tr").count(), hitsOn(last).length);
  assert.equal(await page.getByRole("group", { name: "Sessions with screener hits" }).getByRole("button").count(), dates.length);
  await page.keyboard.press("ArrowLeft");
  await page.waitForURL(`**date=${dates.at(-2)}*`);
  await page.waitForTimeout(300); // let React re-bind the key handler to the new session
  await page.keyboard.press("ArrowRight");
  await page.waitForURL(`**date=${last}*`);
  await page.getByRole("button", { name: "Open", exact: true }).first().click();
  await page.waitForSelector("[role=img] canvas");
  await page.waitForTimeout(1200);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? [] : ["scrollWidth " + document.documentElement.scrollWidth, ...[...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > innerWidth + 1 || (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === "visible" && e.clientWidth > 0)).slice(0, 8)].map((e) => typeof e === "string" ? e : `${e.tagName}.${String(e.className).slice(0, 70)}`));
  assert.deepEqual(wide, [], "page scrolls sideways");
  await page.screenshot({ path: `screenshots/screener-fixture-${width}-${theme}.png`, fullPage: true });
  console.log(`screener-fixture-${width}-${theme}.png ok`);
  await ctx.close();
}
await browser.close();
