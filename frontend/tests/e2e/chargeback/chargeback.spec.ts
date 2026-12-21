import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { DOMAIN_OK } from "../../mock-api/server.ts";

// PRP-134 item 6: the chargeback page and the product metrics page against the mock API
// (SYNTHETIC fixtures only). The stub session is the Viewer persona; other personas are applied
// by rewriting the bearer on every API call.

const domain = encodeURIComponent(DOMAIN_OK);

async function actAs(page: Page, persona: string): Promise<void> {
  const token = `ns-e2e-fake-token.${persona}`;
  await page.route("**/api/v1/**", (route) =>
    route.fallback({
      headers: { ...route.request().headers(), authorization: `Bearer ${token}` },
    }),
  );
}

test("the chargeback page lists cost centers with unallocated first and a coverage figure", async ({
  page,
}) => {
  await page.goto(`/finops/chargeback?domain_id=${domain}`);
  const rows = page.getByTestId("cost-center-row");
  await expect(rows.first()).toBeVisible();
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("Unallocated");
  await expect(page.getByTestId("allocation-coverage")).toContainText("88.5%");
  await expect(page.getByTestId("agents-basis")).toContainText("not available per agent");
  await expect(page.getByTestId("agent-row")).toHaveCount(2);
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/\b(healthy|on track|savings)\b/i);
});

test("chargeback mode shows the pending invoice block and the rule", async ({ page }) => {
  await page.goto(`/finops/chargeback?domain_id=${domain}&mode=chargeback`);
  await expect(page.getByTestId("pending-invoice")).toBeVisible();
  await expect(page.getByTestId("chargeback-basis")).toContainText("billing period has ended");
});

test("a viewer sees no export button", async ({ page }) => {
  await page.goto(`/finops/chargeback?domain_id=${domain}`);
  await expect(page.getByTestId("cost-center-row").first()).toBeVisible();
  await expect(page.getByTestId("export-csv")).toHaveCount(0);
});

test("the mode switch is reachable and changes the view", async ({ page }) => {
  await page.goto(`/finops/chargeback?domain_id=${domain}`);
  await expect(page.getByTestId("cost-center-row").first()).toBeVisible();
  await page.getByRole("radio", { name: "Chargeback" }).click();
  await expect(page).toHaveURL(/mode=chargeback/);
  await expect(page.getByTestId("pending-invoice")).toBeVisible();
});

test("the product metrics page shows two measures with numerator, denominator and target", async ({
  page,
}) => {
  await page.goto(`/metrics/product?domain_id=${domain}`);
  const acceptance = page.getByTestId("block-recommendation_acceptance");
  await expect(acceptance).toBeVisible();
  await expect(acceptance.getByTestId("block-numerator")).toHaveText("18");
  await expect(acceptance.getByTestId("block-denominator")).toHaveText("30");
  await expect(acceptance.getByTestId("block-target")).toContainText("Target (original PRD)");
  await expect(acceptance.getByTestId("block-origin")).toContainText("Synthetic");
  await expect(page.getByTestId("block-agent_metadata_completeness")).toBeVisible();
  // A viewer holds no customer-level permission: the usage blocks are not asked for.
  await expect(page.getByTestId("customer-needs-admin")).toBeVisible();
});

test("an admin sees weekly active users and answer time with the withheld week", async ({
  page,
}) => {
  await actAs(page, "Admin");
  await page.goto(`/metrics/product?domain_id=${domain}`);
  await expect(page.getByTestId("block-copilot_weekly_active_users")).toBeVisible();
  await expect(page.getByTestId("block-copilot_answer_time")).toBeVisible();
  await expect(page.getByTestId("block-comparison")).toContainText("no_baseline");
  await expect(page.getByTestId("block-copilot_weekly_active_users")).toContainText(
    "withheld: fewer people than the minimum group",
  );
});
