// Screenshots at 375/768/1280, light and dark, against the dev server on :3100. Also fails on
// page-level horizontal scroll, console errors, or a chart canvas that did not paint.
//   node scripts/shots.mjs [extra-route ...]
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";

const base = process.env.JOURNAL_URL ?? "http://localhost:3100";
const trades = await (await fetch(`${base}/api/trades?mode=3r`)).json();
const t = trades.find((x) => !x.open) ?? trades[0];
const routes = {
  ledger: "/",
  screener: "/screener",
  trades: "/trades",
  live: "/live",
  ...(t ? { trade: `/trade/${encodeURIComponent(t.symbol)}/${t.screener}/${t.mode}/${t.signal}`, day: `/day/${t.fill}`, symbol: `/symbol/${encodeURIComponent(t.symbol)}` } : {}),
};
const browser = await chromium.launch();
const problems = [];
for (const theme of ["light", "dark"]) {
  for (const width of [375, 768, 1280]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 1, colorScheme: theme });
    await ctx.addInitScript((t) => localStorage.setItem("journal-theme", t), theme);
    for (const [name, path] of Object.entries(routes)) {
      const page = await ctx.newPage();
      const errors = [];
      page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
      page.on("pageerror", (e) => errors.push(String(e)));
      await page.goto(base + path, { waitUntil: "networkidle" });
      await page.waitForTimeout(1500);
      const m = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        // A chart that painted has a canvas with real size.
        charts: [...document.querySelectorAll("[role=img]")].map((el) => { const c = el.querySelector("canvas"); return c ? c.width * c.height : 0; }),
        theme: document.documentElement.dataset.theme,
      }));
      if (m.overflow > 0) problems.push(`${name} ${width} ${theme}: page scrolls sideways by ${m.overflow}px`);
      if (m.charts.some((a) => a === 0)) problems.push(`${name} ${width} ${theme}: a chart did not paint`);
      if (m.theme !== theme) problems.push(`${name} ${width} ${theme}: theme is ${m.theme}`);
      if (errors.length) problems.push(`${name} ${width} ${theme}: ${errors.join(" | ").slice(0, 300)}`);
      await page.screenshot({ path: `screenshots/${name}-${width}-${theme}.png`, fullPage: true });
      console.log(`${name}-${width}-${theme}.png charts=${m.charts.length} overflow=${m.overflow}`);
      await page.close();
    }
    await ctx.close();
  }
}
await browser.close();
assert.deepEqual(problems, []);
