import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { WCAG_TAGS } from "../../helpers/axe.ts";

/**
 * PRP-57 e2e support. The stub session carries the Viewer role and the mock API reads the
 * caller's role from the fake token suffix, so a spec that needs the Admin persona rewrites the
 * bearer on every API call (as the admin-core specs do). The mock stands in for the API's
 * permission checks; nothing here decides access. Mock state is module-level in the mock server
 * process, so these specs use distinct ids and do not depend on running order.
 */
export async function actAsAdmin(page: Page): Promise<void> {
  const token = "ns-e2e-fake-token.Admin";
  await page.route("**/api/v1/**", (route) =>
    route.continue({
      headers: { ...route.request().headers(), authorization: `Bearer ${token}` },
    }),
  );
}

export async function axeViolations(page: Page) {
  // After a modal dialog closes, Fluent's Tabster lifts `aria-hidden` from the app root a moment
  // later; axe run in that gap reports aria-hidden-focus on `#root` (issue 472). Wait for the root
  // to be exposed again unless a dialog is open. A root that stays hidden still fails below.
  await page
    .waitForFunction(
      () =>
        document.querySelector('[role="dialog"]') !== null ||
        document.getElementById("root")?.getAttribute("aria-hidden") !== "true",
      undefined,
      { timeout: 5000 },
    )
    .catch(() => undefined);
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  // Each node's selector and markup are part of the result, so a CI failure names the element
  // (issue 472: an intermittent aria-hidden-focus whose node was never recorded).
  return results.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    nodes: v.nodes.length,
    elements: v.nodes.map((n) => `${n.target.join(" ")} :: ${n.html.slice(0, 240)}`),
  }));
}
