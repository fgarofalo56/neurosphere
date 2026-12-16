import AxeBuilder from "@axe-core/playwright";
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { WCAG_TAGS } from "../helpers/axe.ts";
import { DOMAIN_OK } from "../mock-api/server.ts";
import { LAYOUTS, seedPreferences, type LayoutChoice } from "./a11y/axe-support.ts";
import { closePageList, openPageList } from "./a11y/layout-chrome-support.ts";

// PRP-28 item 2, rewritten for the three layouts by PRP-142 item 12: the app shell (grouped
// navigation, domain switcher, skip link, user menu) against the mock API, in Console, Briefing
// and Map. The stub caller holds only the Viewer role. The navigation is one model drawn three
// ways: Briefing opens it in the "All pages" sheet, Map in the "Browse all pages" drawer, Console
// shows the page list of one area beside its icon rail. The group mechanics (collapse, current
// group, default-closed groups) are shared and are asserted wherever the list shows them.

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
async function openGroup(list: Locator, name: string): Promise<void> {
  const header = list.getByRole("button", { name, exact: true });
  await expect(header).toBeVisible();
  if ((await header.getAttribute("aria-expanded")) !== "true") await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "true");
}

/** The shared group mechanics are drawn whole in Briefing and Map. */
const FULL_LIST_LAYOUTS: readonly LayoutChoice[] = ["briefing", "map"];

for (const layoutId of LAYOUTS) {
  test.describe(`app shell in the ${layoutId} layout`, () => {
    test.beforeEach(async ({ page }) => {
      await seedPreferences(page, { mode: "light", layoutId });
    });

    test("the layout marker, one Primary navigation and one main are present", async ({ page }) => {
      await page.goto("/");
      await expect(page.getByRole("main")).toBeVisible();
      await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
        "data-ui-layout",
        layoutId,
      );
      await expect(page.getByRole("navigation", { name: "Primary" })).toHaveCount(1);
      await expect(page.getByRole("main")).toHaveCount(1);
    });

    test("navigation shows the nine groups with permission-aware entries", async ({ page }) => {
      await seeAllGroups(page);
      await page.goto("/");
      if (layoutId === "console") {
        // One rail button per area that has a visible entry; each area's list holds its links.
        const rail = page.getByRole("group", { name: "Areas" });
        await expect(rail.locator("button[data-rail-area]")).toHaveCount(NAV_GROUPS.length);
        for (const group of NAV_GROUPS) {
          await expect(rail.locator(`button[data-rail-area="${group}"]`)).toBeVisible();
        }
        for (const [group, links] of Object.entries(VIEWER_GROUPS)) {
          const list = await openPageList(page, layoutId, group);
          for (const name of links) {
            await expect(list.getByRole("link", { name, exact: true })).toBeVisible();
          }
        }
        const platform = await openPageList(page, layoutId, "Platform");
        for (const name of PLATFORM_LINKS) {
          await expect(platform.getByRole("link", { name, exact: true })).toBeVisible();
        }
        const admin = await openPageList(page, layoutId, "Admin");
        for (const name of ADMIN_LINKS) {
          await expect(admin.getByRole("link", { name, exact: true })).toBeVisible();
        }
        return;
      }
      const list = await openPageList(page, layoutId);
      for (const group of NAV_GROUPS) {
        await expect(list.getByRole("group", { name: group })).toBeVisible();
        await expect(list.getByRole("button", { name: group, exact: true })).toBeVisible();
      }
      await expect(list.locator("button[data-nav-group]")).toHaveCount(NAV_GROUPS.length);
      for (const group of CLOSED_BY_DEFAULT) {
        const header = list.getByRole("button", { name: group, exact: true });
        await expect(header).toHaveAttribute("aria-expanded", "false");
        await expect(header).not.toHaveAttribute("aria-controls");
        await expect(list.getByRole("group", { name: group }).getByRole("link")).toHaveCount(0);
      }
      for (const [group, links] of Object.entries(VIEWER_GROUPS)) {
        const region = list.getByRole("group", { name: group });
        for (const name of links) {
          await expect(region.getByRole("link", { name, exact: true })).toBeVisible();
        }
      }
      await openGroup(list, "Platform");
      for (const name of PLATFORM_LINKS) {
        await expect(
          list.getByRole("group", { name: "Platform" }).getByRole("link", { name, exact: true }),
        ).toBeVisible();
      }
      await openGroup(list, "Admin");
      for (const name of ADMIN_LINKS) {
        await expect(
          list.getByRole("group", { name: "Admin" }).getByRole("link", { name, exact: true }),
        ).toBeVisible();
      }
    });

    test("a Viewer is not shown the Platform and Admin groups", async ({ page }) => {
      await page.goto("/");
      if (layoutId === "console") {
        const rail = page.getByRole("group", { name: "Areas" });
        await expect(rail.locator("button[data-rail-area]").first()).toBeVisible();
        for (const group of CLOSED_BY_DEFAULT) {
          await expect(rail.locator(`button[data-rail-area="${group}"]`)).toHaveCount(0);
        }
        const overview = await openPageList(page, layoutId, "Overview");
        await expect(overview.getByRole("link", { name: "Viewer", exact: true })).toBeVisible();
        return;
      }
      const list = await openPageList(page, layoutId);
      await expect(
        list
          .getByRole("group", { name: "Overview" })
          .getByRole("link", { name: "Viewer", exact: true }),
      ).toBeVisible();
      for (const group of CLOSED_BY_DEFAULT) {
        await expect(list.getByRole("group", { name: group })).toHaveCount(0);
        await expect(list.getByRole("button", { name: group, exact: true })).toHaveCount(0);
      }
      // The Viewer stub is not suggested the Admin workspace; the route itself still answers 403
      // (hidden-route.spec.ts).
      await expect(list.getByRole("link", { name: "Admin", exact: true })).toHaveCount(0);
    });

    test("the group of the current page cannot be collapsed and writes nothing", async ({
      page,
    }) => {
      await page.goto("/dashboards/cost");
      const list = await openPageList(
        page,
        layoutId,
        layoutId === "console" ? "Cost & usage" : undefined,
      );
      const header = list.getByRole("button", { name: "Cost & usage", exact: true });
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
        list
          .getByRole("group", { name: "Cost & usage" })
          .getByRole("link", { name: "Cost dashboard" }),
      ).toBeVisible();
      const keys = await page.evaluate(() => Object.keys(window.localStorage));
      expect(keys).not.toContain("ns.nav-groups");
    });

    test("a direct visit to a page in a default-closed group opens that group", async ({
      page,
    }) => {
      await seeAllGroups(page);
      await page.goto("/deploy");
      const list = await openPageList(
        page,
        layoutId,
        layoutId === "console" ? "Platform" : undefined,
      );
      const header = list.getByRole("button", { name: "Platform", exact: true });
      await expect(header).toHaveAttribute("aria-expanded", "true");
      await expect(header).toHaveAttribute("aria-disabled", "true");
      const deployment = list.getByRole("group", { name: "Platform" }).getByRole("link", {
        name: "Deployment",
      });
      await expect(deployment).toBeVisible();
      // The entry appears only once permissions load; it must still become the current link.
      await expect(deployment).toHaveAttribute("aria-current", "page");
      if (layoutId !== "console") {
        // Admin, which holds no current page, is still closed.
        await expect(list.getByRole("button", { name: "Admin", exact: true })).toHaveAttribute(
          "aria-expanded",
          "false",
        );
      }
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
      const list = await openPageList(
        page,
        layoutId,
        layoutId === "console" ? "Reports" : undefined,
      );
      await expect(list.getByRole("link", { name: "Reports", exact: true })).toHaveAttribute(
        "href",
        `/reports?domain_id=${encodeURIComponent(DOMAIN_OK)}`,
      );
      await closePageList(page, layoutId);

      // Only the domain id is remembered under a pseudonymous key (the layout choice is seeded).
      const stored = await page.evaluate(() => ({ ...localStorage }));
      const keys = Object.keys(stored).filter((k) => k !== "ns.theme");
      expect(keys).toHaveLength(1);
      expect(keys[0]).toMatch(/^ns\.lastDomain\.[0-9a-f]{32}$/);
      expect(Object.values(stored)).toContain(DOMAIN_OK);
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
  });
}

// ---- shared group mechanics, drawn whole in Briefing and Map -------------------------------------

for (const layoutId of FULL_LIST_LAYOUTS) {
  test.describe(`navigation groups in the ${layoutId} layout`, () => {
    test.beforeEach(async ({ page }) => {
      await seedPreferences(page, { mode: "light", layoutId });
    });

    test("a collapsed group stays collapsed after a reload", async ({ page }) => {
      await page.goto("/dashboards/cost");
      let list = await openPageList(page, layoutId);
      const header = list.getByRole("button", { name: "Agents", exact: true });
      await expect(header).toHaveAttribute("aria-expanded", "true");
      await header.click();
      await expect(header).toHaveAttribute("aria-expanded", "false");
      await expect(list.getByRole("group", { name: "Agents" }).getByRole("link")).toHaveCount(0);
      const stored = await page.evaluate(() => window.localStorage.getItem("ns.nav-groups"));
      expect(JSON.parse(stored ?? "null")).toMatchObject({ state: { choices: { Agents: false } } });

      await page.reload();
      await expect(page.getByRole("main")).toBeVisible();
      list = await openPageList(page, layoutId);
      await expect(list.getByRole("button", { name: "Agents", exact: true })).toHaveAttribute(
        "aria-expanded",
        "false",
      );
      await expect(list.getByRole("group", { name: "Agents" }).getByRole("link")).toHaveCount(0);
      // Other groups keep their default.
      await expect(list.getByRole("button", { name: "Quality", exact: true })).toHaveAttribute(
        "aria-expanded",
        "true",
      );
    });

    test("arrow keys, Home and End move focus across group headers and links", async ({ page }) => {
      await page.goto("/");
      const list = await openPageList(page, layoutId);
      const stops = list.locator("a[href], button[data-nav-group]");
      await expect(stops.first()).toBeVisible();
      await stops.first().focus();
      await page.keyboard.press("ArrowDown");
      await expect(stops.nth(1)).toBeFocused();
      await page.keyboard.press("ArrowDown");
      await expect(stops.nth(2)).toBeFocused();
      await page.keyboard.press("ArrowUp");
      await expect(stops.nth(1)).toBeFocused();

      // From the last Overview link the next stop is the next group's header, then its first link.
      const overview = list.getByRole("group", { name: "Overview" }).getByRole("link").last();
      await overview.focus();
      await page.keyboard.press("ArrowDown");
      await expect(list.getByRole("button", { name: "Cost & usage", exact: true })).toBeFocused();
      await page.keyboard.press("ArrowDown");
      await expect(
        list.getByRole("group", { name: "Cost & usage" }).getByRole("link").first(),
      ).toBeFocused();
      await page.keyboard.press("ArrowUp");
      await expect(list.getByRole("button", { name: "Cost & usage", exact: true })).toBeFocused();

      await page.keyboard.press("End");
      await expect(stops.last()).toBeFocused();
      await page.keyboard.press("Home");
      await expect(stops.first()).toBeFocused();
    });

    test("choosing a page in the list closes it and opens the page", async ({ page }) => {
      await page.goto("/");
      const list = await openPageList(page, layoutId);
      await list.getByRole("link", { name: "Map table", exact: true }).click();
      await expect(page).toHaveURL(/\/map\/table/);
      await expect(list).toBeHidden();
    });
  });
}

// ---- Console: the rail chooses an area, the list shows it ----------------------------------------

test.describe("navigation in the console layout", () => {
  test.beforeEach(async ({ page }) => {
    await seedPreferences(page, { mode: "light", layoutId: "console" });
  });

  test("choosing an area shows its pages and opens a collapsed group", async ({ page }) => {
    await page.goto("/dashboards/cost");
    const header = (await openPageList(page, "console")).getByRole("button", {
      name: "Cost & usage",
      exact: true,
    });
    await expect(header).toHaveAttribute("aria-expanded", "true");
    const agents = await openPageList(page, "console", "Agents");
    await expect(agents.getByRole("link", { name: "Map table", exact: true })).toBeVisible();
    await expect(agents.getByRole("link", { name: "Cost dashboard", exact: true })).toHaveCount(0);
    await agents.getByRole("link", { name: "Map table", exact: true }).click();
    await expect(page).toHaveURL(/\/map\/table/);
  });

  test("arrow keys, Home and End move focus across the rail buttons", async ({ page }) => {
    await page.goto("/");
    const buttons = page.locator("button[data-rail-area]");
    await expect(buttons.first()).toBeVisible();
    await page.locator('button[data-rail-area="Overview"]').focus();
    await page.keyboard.press("ArrowDown");
    await expect(buttons.nth(1)).toBeFocused();
    await page.keyboard.press("End");
    await expect(buttons.last()).toBeFocused();
    await page.keyboard.press("Home");
    await expect(buttons.first()).toBeFocused();
  });
});

// ---- under 720 px ---------------------------------------------------------------------------------

test("console under 720px: the overlay shows the groups, a link closes it", async ({ page }) => {
  await seedPreferences(page, { mode: "light", layoutId: "console" });
  await page.setViewportSize({ width: 600, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "Open navigation" }).click();
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toBeVisible();
  await page.locator('button[data-rail-area="Agents"]').click();
  await nav.getByRole("link", { name: "Map table", exact: true }).click();
  await expect(page).toHaveURL(/\/map\/table/);
  await expect(nav).toBeHidden();
});

test("briefing under 720px: one Menu button opens the sheet and a link closes it", async ({
  page,
}) => {
  await seedPreferences(page, { mode: "light", layoutId: "briefing" });
  await page.setViewportSize({ width: 600, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "Menu" }).click();
  const sheet = page.getByRole("dialog", { name: "Menu" });
  await expect(sheet).toBeVisible();
  const header = sheet.getByRole("button", { name: "Agents", exact: true });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "false");
  await expect(sheet).toBeVisible();
  await header.click();
  await sheet.getByRole("link", { name: "Map table", exact: true }).click();
  await expect(page).toHaveURL(/\/map\/table/);
  await expect(sheet).toBeHidden();
});

test("map under 720px keeps one Primary navigation and one main", async ({ page }) => {
  await seedPreferences(page, { mode: "light", layoutId: "map" });
  await page.setViewportSize({ width: 600, height: 900 });
  await page.goto("/dashboards/cost");
  await expect(page.getByRole("main")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toHaveCount(1);
  await expect(page.getByRole("main")).toHaveCount(1);
});
