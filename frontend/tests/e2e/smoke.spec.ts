import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";

/** Same rules as `axeViolations`, minus Fluent's own focus sentinels (see copilot.spec.ts). */
async function axeViolations(page: import("@playwright/test").Page) {
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

test.describe("smoke", () => {
  test("loads, signs in with the stub and renders the Viewer workspace", async ({ page }) => {
    const workspace = page.waitForResponse(
      (r) => r.url().includes("/api/v1/workspaces/viewer") && r.status() === 200,
    );
    await page.goto("/workspaces/viewer");
    await workspace;
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByRole("heading", { name: /viewer/i }).first()).toBeVisible();
  });

  // The default layout (Briefing) with nothing stored, then each other layout by choice.
  test("home page has no axe violations in the default layout", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
      "data-ui-layout",
      "briefing",
    );
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    expect(await axeViolations(page)).toEqual([]);
  });
});
