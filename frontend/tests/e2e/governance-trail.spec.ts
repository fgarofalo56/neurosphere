import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";
import {
  TRAIL_COMPLETE_ID,
  TRAIL_DECISION_ID,
  TRAIL_DOMAIN,
  TRAIL_FORBIDDEN_ID,
  TRAIL_INTENT_ID,
  TRAIL_INTERACTION_ID,
  TRAIL_PARTIAL_ID,
  TRAIL_PLANE_OFF_ID,
  TRAIL_UNKNOWN_ID,
} from "../mock-api/features/governance-trail.ts";

// PRP-109 item 3: the governance trail page against the mock API (SYNTHETIC fixtures only). The
// stub session is the Viewer persona; the mock stands in for the API's audit.read check by role,
// so the auditor persona is applied to the trail call only.

const AUDITOR_TOKEN = "ns-e2e-fake-token.Auditor";
const url = (violationId: string): string => `/governance/trail?violation_id=${violationId}`;

async function actAsAuditor(page: Page): Promise<void> {
  await page.route("**/api/v1/governance/trail**", (route) =>
    route.continue({
      headers: { ...route.request().headers(), authorization: `Bearer ${AUDITOR_TOKEN}` },
    }),
  );
}

async function axeViolations(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

test("a complete trail renders all ten steps in order, verified", async ({ page }) => {
  await actAsAuditor(page);
  await page.goto(url(TRAIL_COMPLETE_ID));
  const steps = page.getByTestId("trail-step");
  await expect(steps).toHaveCount(10);
  const order = await steps.evaluateAll((els) => els.map((e) => e.getAttribute("data-step")));
  expect(order).toEqual([
    "registered",
    "approved",
    "captured",
    "classified",
    "violation_opened",
    "notified",
    "fix_proposed",
    "fix_approved",
    "fix_verified",
    "violation_resolved",
  ]);
  await expect(page.locator("[data-status='present']")).toHaveCount(10);
  await expect(page.getByTestId("trail-complete")).toBeVisible();
  await expect(page.getByTestId("trail-chain-verified")).toBeVisible();
  await expect(page.getByTestId("trail-truncated")).toHaveCount(0);
  expect(await axeViolations(page)).toEqual([]);
});

test("source links point at the existing pages", async ({ page }) => {
  await actAsAuditor(page);
  await page.goto(url(TRAIL_COMPLETE_ID));
  await expect(page.getByTestId("trail-step")).toHaveCount(10);
  const hrefs = await page
    .locator("[data-testid='trail-step'] a")
    .evaluateAll((els) => els.map((e) => e.getAttribute("href") ?? ""));
  expect(hrefs.some((h) => h.startsWith(`/actions/detail?intent_id=${TRAIL_INTENT_ID}`))).toBe(
    true,
  );
  expect(
    hrefs.some(
      (h) =>
        h.startsWith("/interactions?") &&
        h.includes(`interaction_id=${TRAIL_INTERACTION_ID}`) &&
        h.includes(`domain_id=${encodeURIComponent(TRAIL_DOMAIN)}`),
    ),
  ).toBe(true);
  expect(hrefs.some((h) => h.startsWith("/catalog/entity?entity_id="))).toBe(true);
  expect(hrefs.some((h) => h.startsWith("/governance/violation?"))).toBe(true);
  expect(hrefs.some((h) => h.startsWith("/admin/notifications"))).toBe(true);
  expect(hrefs.some((h) => h.startsWith("/audit?audit_domain="))).toBe(true);
  // The decision id is shown as text, never as a link.
  await expect(page.getByText(`Decision ${TRAIL_DECISION_ID}`).first()).toBeVisible();
  expect(hrefs.some((h) => h.includes(TRAIL_DECISION_ID))).toBe(false);
});

test("missing and failed steps are shown as such, with the chain and truncation banners", async ({
  page,
}) => {
  await actAsAuditor(page);
  await page.goto(url(TRAIL_PARTIAL_ID));
  await expect(page.getByTestId("trail-step")).toHaveCount(10);
  const missing = page.locator("[data-testid='trail-step'][data-step='fix_proposed']");
  await expect(missing).toHaveAttribute("data-status", "missing");
  await expect(missing).toContainText("Missing");
  await expect(missing).toContainText("no time recorded");
  const failed = page.locator("[data-testid='trail-step'][data-step='notified']");
  await expect(failed).toHaveAttribute("data-status", "failed");
  await expect(failed).toContainText("Failed");
  await expect(page.getByTestId("trail-incomplete")).toBeVisible();
  await expect(page.getByTestId("trail-chain-unverified")).toContainText("not verified");
  await expect(page.getByTestId("trail-truncated")).toBeVisible();
  expect(await axeViolations(page)).toEqual([]);
});

test("no violation id shows the empty state and calls nothing", async ({ page }) => {
  const calls: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/v1/governance/trail")) calls.push(r.url());
  });
  await page.goto("/governance/trail");
  await expect(page.getByTestId("trail-empty")).toBeVisible();
  expect(calls).toEqual([]);
});

test("403, 404, 422 and 503 each get their own state", async ({ page }) => {
  await actAsAuditor(page);
  await page.goto(url(TRAIL_FORBIDDEN_ID));
  await expect(page.getByTestId("forbidden-state")).toBeVisible();
  await page.goto(url(TRAIL_UNKNOWN_ID));
  await expect(page.getByTestId("trail-not-found")).toBeVisible();
  await page.goto("/governance/trail?violation_id=not-a-uuid");
  await expect(page.getByTestId("trail-invalid")).toBeVisible();
  await page.goto(url(TRAIL_PLANE_OFF_ID));
  await expect(page.getByTestId("trail-unavailable")).toBeVisible({ timeout: 30_000 });
});

test("a viewer token gets the forbidden state", async ({ page }) => {
  await page.goto(url(TRAIL_COMPLETE_ID));
  await expect(page.getByTestId("forbidden-state")).toBeVisible();
  await expect(page.getByTestId("trail-step")).toHaveCount(0);
});
