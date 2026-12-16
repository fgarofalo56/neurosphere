import type { Page } from "@playwright/test";
import { LAYOUTS, openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES, type RouteSample } from "../a11y/route-samples.ts";
import { expect, test } from "../../e2e-support/fixtures.ts";

// PRP-142 item 7: the cost and usage family on every layout. The same checks run for each route of
// the family in Console, Briefing and Map: layout marker, one h1, no bare canonical id, a page top
// of one short sentence, no "unknown" on a KPI tile and no "unavailable" status text.

const FAMILY_PATTERNS = new Set([
  "/dashboards/cost",
  "/dashboards/latency",
  "/dashboards/coverage",
  "/reconciliation",
  "/finops/forecast",
  "/federation",
  "/reports",
  "/reports/view",
]);

const SAMPLES: readonly RouteSample[] = ROUTE_SAMPLES.filter((s) => FAMILY_PATTERNS.has(s.pattern));

const SUMMARY_MAX_CHARS = 160;
// <cloud>:<customer>:<deployment>:<rest...>, at least four colon-separated segments.
const CANONICAL_ID = "[A-Za-z][\\w-]*(?::[\\w.-]+){3,}";

/** Visible text nodes outside `data-slot="entity-id"` that contain a canonical id. */
async function bareCanonicalIds(page: Page): Promise<string[]> {
  return page.evaluate((source) => {
    const pattern = new RegExp(source);
    const found: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const text = node.textContent ?? "";
      const parent = node.parentElement;
      if (parent === null || !pattern.test(text)) continue;
      if (parent.closest('[data-slot="entity-id"], script, style') !== null) continue;
      if (parent.getClientRects().length === 0) continue;
      found.push(text.trim());
    }
    return found;
  }, CANONICAL_ID);
}

/** Text between the h1 and the first content region: the summary sentence under the title. */
async function pageTopText(page: Page): Promise<string> {
  return page.evaluate(() => {
    const h1 = document.querySelector("main h1");
    const textBlock = h1?.closest('[data-slot="page-header"]')?.firstElementChild;
    if (h1 === null || h1 === undefined || textBlock === null || textBlock === undefined) return "";
    return (textBlock.textContent ?? "").replace(h1.textContent ?? "", "").trim();
  });
}

for (const layoutId of LAYOUTS) {
  test.describe(`cost and usage pages in the ${layoutId} layout`, () => {
    for (const sample of SAMPLES) {
      test(`${sample.name}: names, page top and states`, async ({ page }) => {
        await seedPreferences(page, { mode: "light", layoutId });
        await openSample(page, sample);

        await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
          "data-ui-layout",
          layoutId,
        );
        await expect(page.locator("h1")).toHaveCount(1);

        expect(await bareCanonicalIds(page)).toEqual([]);

        const top = await pageTopText(page);
        expect(top.length).toBeLessThanOrEqual(SUMMARY_MAX_CHARS);

        const tiles = page.locator('main [data-slot="kpi-card"]');
        const tileTexts = await tiles.allTextContents();
        for (const text of tileTexts) {
          expect(text).not.toMatch(/unknown/i);
        }

        await expect(page.locator("main")).not.toContainText(/unavailable/i);
      });
    }
  });
}
