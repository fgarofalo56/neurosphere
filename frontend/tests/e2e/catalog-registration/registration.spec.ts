import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { DOMAIN_OK } from "../../mock-api/server.ts";
import {
  REG_HISTORY_AGENT,
  REG_UNDECLARED_ALPHA,
  REG_UNDECLARED_BETA,
} from "../../mock-api/features/catalog-registration.ts";
import type { RouteSample } from "../a11y/route-samples.ts";
import {
  analyze,
  blocking,
  describeBlocking,
  LAYOUTS,
  MODES,
  seedPreferences,
} from "../a11y/axe-support.ts";
import { tabBudget } from "../a11y/layout-chrome-support.ts";

// PRP-76 item 7: register with owner and scopes, edit and read History, triage an undeclared agent
// and read the completeness tile, all against the mock API (synthetic data). The stub caller is a
// Viewer; the mock reads the persona from the token suffix, so the catalog calls carry the
// Steward token (the mock's stand-in for catalog.curate on the source domain).

const D = encodeURIComponent(DOMAIN_OK);
const STEWARD_TOKEN = "ns-e2e-fake-token.Steward";

async function actAsSteward(page: Page): Promise<void> {
  await page.route("**/api/v1/**", (route) =>
    route.continue({
      headers: { ...route.request().headers(), authorization: `Bearer ${STEWARD_TOKEN}` },
    }),
  );
}

async function choose(page: Page, testId: string, option: string | RegExp): Promise<void> {
  await page.getByTestId(testId).click();
  await page.getByRole("option", { name: option }).first().click();
}

test("a steward registers an agent with an owner and two data scopes and sees every edge", async ({
  page,
}) => {
  await actAsSteward(page);
  await page.goto(`/catalog?domain_id=${D}`);
  await page.getByTestId("new-entity").click();
  await page.getByRole("textbox", { name: /Display name/ }).fill("Registered agent");
  await page.getByRole("textbox", { name: /Platform/ }).fill("foundry");
  await page.getByRole("textbox", { name: /Source id/ }).fill("synthetic-source");
  await page.getByRole("textbox", { name: /Tags/ }).fill("finance, beta");
  await page.getByRole("textbox", { name: /Capabilities/ }).fill("document.summarize");

  // Option 0 is "no owner"; pick the first real owner.
  await page.getByTestId("owner-picker").click();
  await page.getByRole("option").nth(1).click();

  const scope = page.getByTestId("scope-picker");
  await scope.getByTestId("scope-source").click();
  await page.getByRole("option").first().click();
  await scope.getByTestId("scope-add").click();
  await scope.getByTestId("scope-source").click();
  await page.getByRole("option").nth(1).click();
  await choose(page, "scope-access", "Writes");
  await scope.getByTestId("scope-add").click();
  await expect(page.getByTestId("scope-item")).toHaveCount(2);

  await page.getByTestId("entity-form-review").click();
  await expect(page.getByTestId("change-target")).toContainText("New agent");
  await page.getByRole("textbox", { name: /Reason/ }).fill("registering a new agent");
  await page.getByRole("button", { name: "Confirm change" }).click();

  const result = page.getByTestId("registration-result");
  await expect(result).toBeVisible();
  await expect(page.getByTestId("registration-entity-saved")).toContainText(
    "commercial:e2e:catalog:agent:",
  );
  const edges = page.getByTestId("edge-result");
  await expect(edges).toHaveCount(3);
  await expect(page.locator("[data-testid='edge-result'][data-outcome='created']")).toHaveCount(3);
  await expect(page.locator("[data-testid='edge-result'][data-relation='owned_by']")).toHaveCount(
    1,
  );
  await expect(page.locator("[data-testid='edge-result'][data-relation='reads']")).toHaveCount(1);
  await expect(page.locator("[data-testid='edge-result'][data-relation='writes']")).toHaveCount(1);
  await expect(page.getByTestId("registration-edge-summary")).toContainText("3");

  await page.getByTestId("registration-done").click();
  await expect(page).toHaveURL(/\/catalog\/entity\?.*entity_id=/);

  // Edit the capabilities, then read History: an entity the mock holds no revisions for is a
  // legacy entity, so History shows exactly one reconstructed revision and invents nothing.
  await page.getByTestId("entity-edit").click();
  await page
    .getByRole("textbox", { name: /Capabilities/ })
    .fill("document.summarize, ledger.query");
  await page.getByTestId("entity-form-review").click();
  await expect(page.getByTestId("change-diff-row").filter({ hasText: "ledger.query" })).toHaveCount(
    1,
  );
  await page.getByRole("textbox", { name: /Reason/ }).fill("add a capability");
  await page.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("change-done")).toContainText("Entity updated");

  await page.getByTestId("entity-tab-history").click();
  await expect(page.getByTestId("history-tab")).toBeVisible();
  await expect(page.getByTestId("history-row")).toHaveCount(1);
  await expect(page.getByTestId("history-reconstructed-note")).toBeVisible();
});

test("History lists revisions with a gap and diffs two versions' capabilities", async ({
  page,
}) => {
  await actAsSteward(page);
  await page.goto(
    `/catalog/entity?domain_id=${D}&entity_id=${encodeURIComponent(REG_HISTORY_AGENT)}`,
  );
  await page.getByTestId("entity-tab-history").click();
  await expect(page.getByTestId("history-tab")).toBeVisible();
  // Revisions 4, 2 and 1 are stored; version 3 is a visible gap.
  await expect(page.getByTestId("history-row")).toHaveCount(3);
  await expect(page.getByTestId("history-gap")).toHaveCount(1);

  await choose(page, "diff-from", "1");
  await choose(page, "diff-to", "2");
  const diff = page.getByTestId("revision-diff");
  await expect(diff).toBeVisible();
  await expect(page.getByTestId("capabilities-added")).toContainText("ledger.query");
  await expect(page.getByTestId("tags-added")).toContainText("beta");
  await expect(page.getByTestId("capabilities-removed-none")).toBeVisible();

  // Data scopes are relationships, not entity fields: listed beside the diff, never inside it.
  const scopes = page.getByTestId("declared-scopes");
  await expect(scopes).toBeVisible();
  await expect(page.getByTestId("declared-scopes-note")).toContainText("not part of version diffs");
  await expect(diff).not.toContainText("declared-scopes");
});

test("triaging an undeclared agent registers the draft and reports it saved", async ({ page }) => {
  await actAsSteward(page);
  await page.goto(`/catalog/undeclared?domain_id=${D}`);
  await expect(page.getByTestId("undeclared-page")).toBeVisible();
  const rows = page.getByTestId("undeclared-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toHaveAttribute("data-agent", REG_UNDECLARED_ALPHA);
  await expect(rows.nth(1)).toHaveAttribute("data-agent", REG_UNDECLARED_BETA);

  await page.getByRole("button", { name: "Register Undeclared alpha" }).click();
  const panel = page.getByTestId("register-panel");
  await expect(panel).toBeVisible();
  // The edit form opens prefilled for that draft.
  await expect(panel.getByRole("textbox", { name: /Display name/ })).toHaveValue(
    "Undeclared alpha",
  );
  // The mock's draft carries no platform or source id, which the form requires.
  await panel.getByRole("textbox", { name: /Platform/ }).fill("foundry");
  await panel.getByRole("textbox", { name: /Source id/ }).fill("synthetic-source");
  await panel.getByRole("textbox", { name: /Capabilities/ }).fill("document.summarize");
  await page.getByTestId("entity-form-review").click();
  await page.getByRole("textbox", { name: /Reason/ }).fill("registering a discovered agent");
  await page.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("undeclared-saved")).toBeVisible();
  await expect(page.getByTestId("register-panel")).toHaveCount(0);
});

test("the explorer shows the completeness tile with the all-three percentage", async ({ page }) => {
  await page.goto(`/catalog?domain_id=${D}`);
  const tile = page.getByTestId("completeness-tile");
  await expect(tile).toBeVisible();
  await expect(page.getByTestId("completeness-all_three-ratio")).toHaveText("50%");
  await expect(page.getByTestId("completeness-owner-ratio")).toHaveText("75%");
  // Wording never calls the estate complete or compliant.
  await expect(tile).not.toContainText(/compliant|fully complete/i);
  await page.getByTestId("completeness-undeclared-link").click();
  await expect(page).toHaveURL(/\/catalog\/undeclared/);
});

for (const layoutId of LAYOUTS) {
  test(`keyboard: the undeclared table and Register work without a pointer in ${layoutId}`, async ({
    page,
  }) => {
    await seedPreferences(page, { mode: "light", layoutId });
    await actAsSteward(page);
    await page.goto(`/catalog/undeclared?domain_id=${D}`);
    await expect(page.getByTestId("undeclared-row")).toHaveCount(2);
    const register = page.getByRole("button", { name: "Register Undeclared alpha" });
    // Tab from the top of the page until the first Register button has focus. The h1 takes no
    // focus, so the walk starts at the page top and first crosses the layout's own chrome, whose
    // stops are counted in CHROME_TAB_STOPS; the page adds the table's few stops.
    const budget = tabBudget(layoutId, 8);
    await page.locator("main h1").first().focus();
    for (let i = 0; i < budget; i += 1) {
      if (await register.evaluate((el) => el === document.activeElement)) break;
      await page.keyboard.press("Tab");
    }
    await expect(register).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("register-panel")).toBeVisible();
    await expect(page.getByRole("textbox", { name: /Display name/ })).toBeVisible();
  });
}

const SAMPLES: readonly RouteSample[] = [
  {
    pattern: "/catalog/undeclared",
    name: "undeclared agents",
    url: `/catalog/undeclared?domain_id=${D}`,
    ready: "[data-testid='undeclared-row']",
  },
  {
    pattern: "/catalog",
    name: "explorer completeness tile",
    url: `/catalog?domain_id=${D}`,
    ready: "[data-testid='completeness-all_three-ratio']",
  },
];

for (const sample of SAMPLES) {
  for (const mode of MODES) {
    test(`axe: ${sample.name} in ${mode}`, async ({ page }) => {
      await seedPreferences(page, { mode });
      await actAsSteward(page);
      await page.goto(sample.url);
      await expect(page.locator(sample.ready).first()).toBeVisible({ timeout: 30_000 });
      await page.waitForLoadState("networkidle");
      const { violations } = await analyze(page);
      expect(blocking(violations), describeBlocking(violations)).toEqual([]);
    });
  }
}
