import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { WCAG_TAGS } from "../../helpers/axe.ts";

/**
 * PRP-53 e2e support. The stub session carries the Viewer role and the mock API reads the caller's
 * role from the fake token suffix (stubMsal.ts), so a spec that needs another persona rewrites
 * the bearer on every API call, as the audit and a11y specs do. The mock stands in for the API's
 * permission checks; nothing here decides access.
 */
export async function actAs(page: Page, persona: "Admin" | "Auditor"): Promise<void> {
  const token = `ns-e2e-fake-token.${persona}`;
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

/** A reason code the API accepts (lower-case snake case). */
export const REASON = "e2e_change";
