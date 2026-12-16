import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES } from "../a11y/route-samples.ts";
import { WIDE, visualMatrix, type VisualShot } from "./visual-matrix.ts";

// PRP-30 item 10, re-planned for the three layouts by PRP-142 item 12: pixel baselines (Linux
// only, authoritative in the pinned Playwright image; see frontend/scripts/update-visual-baselines.mjs).
// The set of images is `visualMatrix()` in visual-matrix.ts: 105 files (Full 78, Smoke 15, High
// contrast 3, First run 6, Narrow 3), theme pack `default` only. tests/static/visual-baselines.test.ts
// compares the files on disk with that list. Only the `visual` project runs this file.

test.use({
  viewport: { width: WIDE.width, height: WIDE.height },
  timezoneId: "UTC",
  locale: "en-US",
  colorScheme: "light",
  reducedMotion: "reduce",
});

const FIXED_NOW = new Date("2026-10-24T12:00:00.000Z");

function sampleFor(pattern: string) {
  const sample = ROUTE_SAMPLES.find((s) => s.pattern === pattern);
  if (!sample) throw new Error(`no route sample for ${pattern}`);
  return sample;
}

/** Four sources, none connected: the state that shows each layout's first-run welcome. */
async function noSourceConnected(page: Page): Promise<void> {
  await page.route("**/api/v1/sources/status*", async (route) => {
    await route.fulfill({
      json: {
        sources: ["foundry", "apim_gateway", "billing", "azure_monitor_telemetry"].map(
          (source) => ({
            source,
            state: "not_connected",
            last_success_at: null,
            available: true,
          }),
        ),
      },
    });
  });
  // The Connectors page reads the administrator view of the same status.
  await page.route("**/api/v1/admin/sources/status*", async (route) => {
    await route.fulfill({
      json: {
        sources: ["foundry", "apim_gateway", "billing", "azure_monitor_telemetry"].map(
          (source) => ({
            source,
            state: "not_connected",
            last_success_at: null,
            available: true,
            reason: null,
          }),
        ),
        connectors: [],
      },
    });
  });
}

async function shoot(page: Page, s: VisualShot): Promise<void> {
  // A fixed (non-ticking) clock makes every "x minutes ago" label deterministic.
  await page.clock.setFixedTime(FIXED_NOW);
  if (s.width !== WIDE.width) await page.setViewportSize({ width: s.width, height: WIDE.height });
  await seedPreferences(page, { mode: s.mode, layoutId: s.layout });
  if (s.firstRun) await noSourceConnected(page);
  await openSample(page, sampleFor(s.page.pattern), s.layout);
  await page.evaluate(() => document.fonts.ready);
  // The map is WebGL (software rendered in headless); the canvas is masked, never compared.
  const masks = [page.locator("canvas"), page.getByTestId("map-canvas")];
  await expect(page).toHaveScreenshot(s.file, {
    animations: "disabled",
    caret: "hide",
    mask: masks,
    maxDiffPixelRatio: 0.01,
    threshold: 0.2,
  });
}

for (const s of visualMatrix()) {
  test(`visual: ${s.kind} ${s.page.slug} in ${s.layout} ${s.mode}`, async ({ page }) => {
    await shoot(page, s);
  });
}
