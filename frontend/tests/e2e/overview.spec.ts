import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";
import { DOMAIN_OK } from "../mock-api/server.ts";
import { LAYOUTS, seedPreferences, type LayoutChoice } from "./a11y/axe-support.ts";

// PRP-28 item 8, rewritten for the three layout homes by PRP-142 item 12: the home of each layout
// against the mock API. The stub caller holds only the Viewer role. The homes show different
// things (Console a KPI strip and panels, Briefing a sentence and figures, Map the estate map with
// side cards); what they share is asserted here: one heading, the spend read, links on the same
// domain, and no axe violations. The home page-rules (summary length, ids, empty states) are
// covered for every layout by layout-rules.spec.ts.

/** Same rules as `axeViolations`, minus Fluent's own focus sentinels (see copilot.spec.ts). */
async function axeViolationsIgnoringTabster(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

const HOME = `/?domain_id=${encodeURIComponent(DOMAIN_OK)}`;

/** The element that marks each layout's home (or its first-run state) once it has loaded. */
const HOME_MARKER: Record<LayoutChoice, string> = {
  console: '[data-testid="console-home"], [data-testid="console-first-run"]',
  briefing: '[data-testid="briefing-home"], [data-testid="briefing-first-run"]',
  map: '[data-testid="map-home"]',
};

for (const layoutId of LAYOUTS) {
  test.describe(`home in the ${layoutId} layout`, () => {
    test.beforeEach(async ({ page }) => {
      await seedPreferences(page, { mode: "light", layoutId });
    });

    test("renders one heading and the layout's own home for the Viewer", async ({ page }) => {
      await page.goto(HOME);
      await expect(page.locator(HOME_MARKER[layoutId]).first()).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(page.getByRole("main")).toHaveCount(1);
    });

    test("reads the last 7 days of spend once for the selected domain", async ({ page }) => {
      const api = page.waitForResponse(
        (r) => r.url().includes("/dashboards/domains/") && r.status() === 200,
      );
      await page.goto(HOME);
      const url = new URL((await api).url());
      expect(url.searchParams.get("days")).toBe("7");
      expect(decodeURIComponent(url.pathname)).toContain(DOMAIN_OK);
    });

    // The Map home keeps all four figures in its strip and says "unavailable" for one the caller
    // may not read, so only Console and Briefing leave the approval figures out.
    test("the approval figures do not appear for a Viewer", async ({ page }) => {
      test.skip(layoutId === "map", "the Map home shows every figure and marks the forbidden ones");
      await page.goto(HOME);
      await expect(page.locator(HOME_MARKER[layoutId]).first()).toBeVisible();
      await expect(page.getByTestId("kpi-approval")).toHaveCount(0);
      await expect(page.getByTestId("kpi-confirmation")).toHaveCount(0);
    });

    test("a link on the home carries the same domain", async ({ page }) => {
      await page.goto(HOME);
      await expect(page.locator(HOME_MARKER[layoutId]).first()).toBeVisible();
      const d = encodeURIComponent(DOMAIN_OK);
      const links = page.getByRole("main").locator(`a[href*="domain_id=${d}"]`);
      await expect(links.first()).toBeVisible();
    });

    test("has no axe violations", async ({ page }) => {
      await page.goto(HOME);
      await expect(page.locator(HOME_MARKER[layoutId]).first()).toBeVisible();
      expect(await axeViolationsIgnoringTabster(page)).toEqual([]);
    });
  });
}
