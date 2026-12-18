import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";
import {
  ENF_BINDING_AUDIT_ID,
  ENF_BINDING_DRIFTED_ID,
  ENF_BINDING_ENFORCE_ID,
  ENF_BINDING_OBSERVE_ID,
  ENF_DOMAIN,
  ENF_INTENT_ID,
} from "../mock-api/features/governance-enforcement.ts";

// PRP-112 item 6: the enforcement bindings page against the mock API (SYNTHETIC fixtures only).
// The stub session is the Viewer persona; the steward persona (action.propose and
// govpolicy.manage in the mock) is applied to the enforcement API calls only, and the stub
// `/me/domains` entry of the domain gains govpolicy.manage so record and check are enabled. The
// mock is stateless, so the tests may run in parallel.

const STEWARD_TOKEN = "ns-e2e-fake-token.Steward";
const PAGE = `/governance/enforcement?domain_id=${encodeURIComponent(ENF_DOMAIN)}`;

interface DomainEntryWire {
  readonly domain_id: string;
  readonly permissions: readonly string[];
}

async function actAsSteward(page: Page): Promise<void> {
  await page.route("**/api/v1/governance/enforcement/**", (route) =>
    route.continue({
      headers: { ...route.request().headers(), authorization: `Bearer ${STEWARD_TOKEN}` },
    }),
  );
  await page.route("**/api/v1/me/domains", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { items: DomainEntryWire[] };
    const items = body.items.map((d) =>
      d.domain_id === ENF_DOMAIN
        ? { ...d, permissions: [...d.permissions, "govpolicy.read", "govpolicy.manage"] }
        : d,
    );
    await route.fulfill({ response, json: { ...body, items } });
  });
}

function panel(page: Page, bindingId: string) {
  return page.locator(`[data-binding-id='${bindingId}']`);
}

test("lists the gateway bindings with what the point can block and the twin-only note", async ({
  page,
}) => {
  await page.goto(PAGE);
  await expect(page.getByTestId("enforcement-binding")).toHaveCount(4);
  const first = panel(page, ENF_BINDING_ENFORCE_ID);
  await expect(first.getByTestId("binding-capability")).toContainText("APIM gateway");
  await expect(first.getByTestId("binding-note")).toContainText("G17");
});

test("audit and observe bindings offer no apply", async ({ page }) => {
  await actAsSteward(page);
  await page.goto(PAGE);
  const audit = panel(page, ENF_BINDING_AUDIT_ID);
  await expect(audit.getByTestId("binding-not-enforce")).toBeVisible();
  await expect(audit.getByTestId("apply-canary")).toBeDisabled();
  const observe = panel(page, ENF_BINDING_OBSERVE_ID);
  await expect(observe.getByTestId("binding-advisory")).toContainText("observe mode");
  await expect(observe.getByTestId("apply-canary")).toBeDisabled();
});

test("drafting a canary apply confirms the exact target and links to the action", async ({
  page,
}) => {
  await actAsSteward(page);
  await page.goto(PAGE);
  const enforce = panel(page, ENF_BINDING_ENFORCE_ID);
  await enforce.getByTestId("apply-canary").click();
  const dialog = page.getByTestId("change-confirm-dialog");
  await expect(dialog.getByTestId("change-target")).toContainText(ENF_BINDING_ENFORCE_ID);
  await dialog.getByRole("textbox").fill("allow-list on the canary product");
  await dialog.getByRole("button", { name: /confirm/i }).click();
  const drafted = enforce.getByTestId("binding-drafted");
  await expect(drafted).toBeVisible();
  const link = drafted.getByRole("link", { name: "Open the action" });
  expect(await link.getAttribute("href")).toContain(`intent_id=${ENF_INTENT_ID}`);
  await drafted.getByTestId("record").click();
  await expect(drafted).toContainText("Result recorded");
});

test("check shows drift for a binding the gateway no longer matches", async ({ page }) => {
  await actAsSteward(page);
  await page.goto(PAGE);
  const drifted = panel(page, ENF_BINDING_DRIFTED_ID);
  await drifted.getByTestId("check").click();
  await expect(drifted.getByTestId("binding-check")).toHaveAttribute("data-drifted", "true");
});

test("the page has no WCAG violations", async ({ page }) => {
  await page.goto(PAGE);
  await expect(page.getByTestId("enforcement-binding")).toHaveCount(4);
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  expect(results.violations.map((v) => v.id)).toEqual([]);
});
