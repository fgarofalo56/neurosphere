// Headless render check: node temp/ui-directions/check.cjs [a b c]
// Uses the Playwright already installed under frontend/node_modules (no install step).
const path = require("path");
const fs = require("fs");
const { pathToFileURL } = require("url");
const here = __dirname;
const { chromium } = require(path.join(here, "..", "..", "frontend", "node_modules", "@playwright", "test"));

// Each direction file declares window.NS_TEST = { home: [selectors to click in order], ... }.
async function clicks(page, key) {
  const sels = await page.evaluate((k) => window.NS_TEST[k], key);
  for (const sel of sels) { await page.click(sel); await page.waitForTimeout(60); }
}
const SCREENS = ["home", "map", "catalog", "sources"];
(async () => {
  const which = process.argv.slice(2).length ? process.argv.slice(2) : ["a", "b", "c"];
  const shots = path.join(here, "shots");
  fs.mkdirSync(shots, { recursive: true });
  const browser = await chromium.launch();
  let failed = 0;
  for (const name of which) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    const requests = [];
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
    page.on("request", (r) => { if (!r.url().startsWith("file:") && !r.url().startsWith("data:")) requests.push(r.url()); });
    await page.goto(pathToFileURL(path.join(here, name + ".html")).href);
    let count = 0;
    for (const theme of ["first", "second"]) {
      if (theme === "second") await page.click("#themeToggle");
      const t = await page.evaluate(() => document.documentElement.dataset.theme);
      for (const s of SCREENS) {
        await clicks(page, s);
        await page.waitForTimeout(150);
        const visible = await page.evaluate((s) => { const el = document.querySelector(`[data-screen="${s}"]`); return !!el && !el.hidden && el.getBoundingClientRect().height > 100; }, s);
        if (!visible) errors.push(`screen ${s} not visible`);
        await page.screenshot({ path: path.join(shots, `${name}-${s}-${t}.png`) });
        count++;
      }
    }
    // extra states: governance tab and first-run
    for (const label of ["governance", "firstrun"]) {
      await clicks(page, label);
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(shots, `${name}-${label}.png`) });
      count++;
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    if (overflow) errors.push("horizontal overflow at 1440");
    console.log(`${name}: ${count} screenshots, console errors: ${errors.length}, network requests: ${requests.length}`);
    errors.forEach((e) => console.log("   ! " + e));
    requests.forEach((e) => console.log("   net " + e));
    failed += errors.length + requests.length;
    await page.close();
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})();
