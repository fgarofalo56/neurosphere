import AxeBuilder from "@axe-core/playwright";
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";
import { DOMAIN_OK } from "../mock-api/server.ts";

// PRP-28 item 2: the app shell (grouped navigation, domain switcher, skip link, user menu) against
// the mock API. The stub caller holds only the Viewer role.

/** Same rules as `axeViolations`, minus Fluent's own focus sentinels (see copilot.spec.ts). */
async function axeViolationsIgnoringTabster(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

/** The nine groups, in display order (mirrors NAV_GROUPS in src/app/navigation.ts). */
const NAV_GROUPS = [
  "Overview",
  "Cost & usage",
  "Agents",
  "Quality",
  "Review & curation",
  "Governance",
  "Reports",
  "Platform",
  "Admin",
] as const;

/** Links a Viewer session sees in each always-visible group (a subset: later PRPs add entries). */
const VIEWER_GROUPS: Record<string, string[]> = {
  Overview: ["Home"],
  "Cost & usage": ["Cost dashboard", "Latency dashboard", "Coverage dashboard", "Reconciliation"],
  Agents: ["Map", "Map table", "Trace replay", "Find an agent"],
  Quality: ["Quality", "Recommendations"],
  "Review & curation": ["Review", "Actions"],
  Governance: ["Gateways", "Publication"],
  Reports: ["Reports"],
};

/** Groups that start closed on a first visit. */
const CLOSED_BY_DEFAULT = ["Platform", "Admin"];

const PLATFORM_LINKS = ["Deployment", "Capabilities", "Execution control", "MCP servers"];
const ADMIN_LINKS = ["Admin: Identity", "Admin: Domains", "Admin: System"];

/**
 * A session that can see Platform (config.manage in a readable domain) and Admin (the Admin role).
 * The e2e stub fixes the role in a module served to the page, so the module text is rewritten, and
 * the domain list gains the permission. Nothing here decides access: the API does.
 */
async function seeAllGroups(page: Page): Promise<void> {
  await page.route("**/tests/e2e-support/stubMsal.ts*", async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replaceAll('["Viewer"]', '["Admin"]');
    await route.fulfill({ response, body });
  });
  await page.route("**/api/v1/me/domains*", async (route) => {
    const response = await route.fetch();
    const json = (await response.json()) as { items: { permissions: string[] }[] };
    for (const item of json.items) {
      item.permissions = [...item.permissions, "config.manage", "policy.manage"];
    }
    await route.fulfill({ response, json });
  });
}

/** Opens a group by its header button unless it is already open. */
async function openGroup(nav: Locator, name: string): Promise<void> {
  const header = nav.getByRole("button", { name, exact: true });
  await expect(header).toBeVisible();
  if ((await header.getAttribute("aria-expanded")) !== "true") await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "true");
}

test("navigation shows the nine groups with permission-aware entries", async ({ page }) => {
  await seeAllGroups(page);
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Primary" });
  for (const group of NAV_GROUPS) {
    await expect(nav.getByRole("group", { name: group })).toBeVisible();
    await expect(nav.getByRole("button", { name: group, exact: true })).toBeVisible();
  }
  await expect(nav.locator("button[data-nav-group]")).toHaveCount(NAV_GROUPS.length);
  for (const group of CLOSED_BY_DEFAULT) {
    const header = nav.getByRole("button", { name: group, exact: true });
    await expect(header).toHaveAttribute("aria-expanded", "false");
    await expect(header).not.toHaveAttribute("aria-controls");
    await expect(nav.getByRole("group", { name: group }).getByRole("link")).toHaveCount(0);
  }
  for (const [group, links] of Object.entries(VIEWER_GROUPS)) {
    const region = nav.getByRole("group", { name: group });
    for (const name of links) {
      await expect(region.getByRole("link", { name, exact: true })).toBeVisible();
    }
  }
  await openGroup(nav, "Platform");
  for (const name of PLATFORM_LINKS) {
    await expect(
      nav.getByRole("group", { name: "Platform" }).getByRole("link", { name, exact: true }),
    ).toBeVisible();
  }
  await openGroup(nav, "Admin");
  for (const name of ADMIN_LINKS) {
    await expect(
      nav.getByRole("group", { name: "Admin" }).getByRole("link", { name, exact: true }),
    ).toBeVisible();
  }
});

test("a Viewer is not shown the Platform and Admin groups", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Primary" });
  const overview = nav.getByRole("group", { name: "Overview" });
  await expect(overview.getByRole("link", { name: "Viewer", exact: true })).toBeVisible();
  for (const group of CLOSED_BY_DEFAULT) {
    await expect(nav.getByRole("group", { name: group })).toHaveCount(0);
    await expect(nav.getByRole("button", { name: group, exact: true })).toHaveCount(0);
  }
  // The Viewer stub is not suggested the Admin workspace; the route itself still answers 403
  // (hidden-route.spec.ts).
  await expect(nav.getByRole("link", { name: "Admin", exact: true })).toHaveCount(0);
});

test("a collapsed group stays collapsed after a reload", async ({ page }) => {
  await page.goto("/dashboards/cost");
  const nav = page.getByRole("navigation", { name: "Primary" });
  const header = nav.getByRole("button", { name: "Agents", exact: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "false");
  await expect(nav.getByRole("group", { name: "Agents" }).getByRole("link")).toHaveCount(0);
  const stored = await page.evaluate(() => window.localStorage.getItem("ns.nav-groups"));
  expect(JSON.parse(stored ?? "null")).toMatchObject({ state: { choices: { Agents: false } } });

  await page.reload();
  const again = page.getByRole("navigation", { name: "Primary" });
  await expect(again.getByRole("button", { name: "Agents", exact: true })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await expect(again.getByRole("group", { name: "Agents" }).getByRole("link")).toHaveCount(0);
  // Other groups keep their default.
  await expect(again.getByRole("button", { name: "Quality", exact: true })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
});

test("the group of the current page cannot be collapsed and writes nothing", async ({ page }) => {
  await page.goto("/dashboards/cost");
  const nav = page.getByRole("navigation", { name: "Primary" });
  const header = nav.getByRole("button", { name: "Cost & usage", exact: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await expect(header).toHaveAttribute("aria-disabled", "true");
  // Playwright treats aria-disabled as not enabled, so force the click a user could make.
  await header.click({ force: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await header.focus();
  await page.keyboard.press("Enter");
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await expect(header).toBeFocused();
  await expect(
    nav.getByRole("group", { name: "Cost & usage" }).getByRole("link", { name: "Cost dashboard" }),
  ).toBeVisible();
  const keys = await page.evaluate(() => Object.keys(window.localStorage));
  expect(keys).not.toContain("ns.nav-groups");
});

test("a direct visit to a page in a default-closed group opens that group", async ({ page }) => {
  await seeAllGroups(page);
  await page.goto("/deploy");
  const nav = page.getByRole("navigation", { name: "Primary" });
  const header = nav.getByRole("button", { name: "Platform", exact: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await expect(header).toHaveAttribute("aria-disabled", "true");
  const deployment = nav.getByRole("group", { name: "Platform" }).getByRole("link", {
    name: "Deployment",
  });
  await expect(deployment).toBeVisible();
  // The entry appears only once permissions load; it must still become the current link.
  await expect(deployment).toHaveAttribute("aria-current", "page");
  // Admin, which holds no current page, is still closed.
  await expect(nav.getByRole("button", { name: "Admin", exact: true })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
});

test("under 720px the overlay shows the groups: a header keeps it open, a link closes it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 600, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "Open navigation" }).click();
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toBeVisible();
  const header = nav.getByRole("button", { name: "Agents", exact: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "false");
  await expect(nav).toBeVisible();
  await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await expect(nav).toBeVisible();
  await nav.getByRole("link", { name: "Map table", exact: true }).click();
  await expect(page).toHaveURL(/\/map\/table/);
  await expect(nav).toBeHidden();
});

test("domain switcher lists domains, writes the URL and carries it into nav links", async ({
  page,
}) => {
  await page.goto("/quality");
  const switcher = page.getByRole("combobox", { name: "Domain" });
  await expect(switcher).toBeVisible();
  await switcher.click();
  await expect(page.getByRole("option", { name: "Finance" })).toBeVisible();
  await expect(
    page.getByRole("option", {
      name: /^Viewer only/,
    }),
  ).toBeVisible();
  await expect(page.getByRole("option", { name: /name unavailable/ })).toHaveCount(0);
  await page.getByRole("option", { name: "Finance" }).click();

  await expect(page).toHaveURL(new RegExp(`domain_id=${encodeURIComponent(DOMAIN_OK)}`));
  expect(new URL(page.url()).pathname).toBe("/quality");
  const link = page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: "Reports", exact: true });
  await expect(link).toHaveAttribute("href", `/reports?domain_id=${encodeURIComponent(DOMAIN_OK)}`);

  // Only the domain id is remembered, under a pseudonymous key.
  const stored = await page.evaluate(() => ({ ...localStorage }));
  const keys = Object.keys(stored);
  expect(keys).toHaveLength(1);
  expect(keys[0]).toMatch(/^ns\.lastDomain\.[0-9a-f]{32}$/);
  expect(Object.values(stored)).toEqual([DOMAIN_OK]);
});

test("a landing without domain_id is rewritten to the default and Back skips the bare URL", async ({
  page,
}) => {
  await page.goto("/quality");
  await expect(page).toHaveURL(/domain_id=/);
  expect(new URL(page.url()).pathname).toBe("/quality");
  // Replaced, not pushed: going Back leaves the app instead of returning to the bare URL.
  await page.goBack();
  expect(page.url()).not.toContain("/quality");
});

test("skip link, navigation and menus work from the keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("main")).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();

  // The user menu opens with the keyboard and offers sign out.
  const account = page.getByRole("button", { name: "Account: Viewer" });
  await account.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
  await page.keyboard.press("Escape");

  // The domain switcher opens and selects with the keyboard.
  const switcher = page.getByRole("combobox", { name: "Domain" });
  await switcher.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("option", { name: "Finance" })).toBeVisible();
  await page.keyboard.press("Escape");
});

test("shell has no axe violations", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Domain" })).toBeVisible();
  expect(await axeViolationsIgnoringTabster(page)).toEqual([]);
  await page.getByRole("combobox", { name: "Domain" }).click();
  await expect(page.getByRole("option", { name: "Finance" })).toBeVisible();
  expect(await axeViolationsIgnoringTabster(page)).toEqual([]);
});

test("arrow keys, Home and End move focus across group headers and links", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Primary" });
  const stops = nav.locator("a[href], button[data-nav-group]");
  await expect(stops.first()).toBeVisible();
  await stops.first().focus();
  await page.keyboard.press("ArrowDown");
  await expect(stops.nth(1)).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(stops.nth(2)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(stops.nth(1)).toBeFocused();

  // From the last Overview link the next stop is the next group's header, then its first link.
  const overview = nav.getByRole("group", { name: "Overview" }).getByRole("link").last();
  await overview.focus();
  await page.keyboard.press("ArrowDown");
  await expect(nav.getByRole("button", { name: "Cost & usage", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(
    nav.getByRole("group", { name: "Cost & usage" }).getByRole("link").first(),
  ).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(nav.getByRole("button", { name: "Cost & usage", exact: true })).toBeFocused();

  await page.keyboard.press("End");
  await expect(stops.last()).toBeFocused();
  await page.keyboard.press("Home");
  await expect(stops.first()).toBeFocused();
});
