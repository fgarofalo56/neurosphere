import type { Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { DOMAIN_OK } from "../mock-api/server.ts";
import { LAYOUTS } from "./a11y/axe-support.ts";

// PRP-142 item 12: the layout switcher in the account menu. Choosing a layout swaps the shell in
// place (no page load), keeps the route, the query string and the selected domain, is restored by a
// reload, has no navigation entry of its own, and an old stored style or the removed `classic`
// layout resolve as documented (README of design-system/layouts).

const LABELS = { console: "Console", briefing: "Briefing", map: "Map" } as const;
const PATH = "/dashboards/cost";
const QUERY = `domain_id=${encodeURIComponent(DOMAIN_OK)}&tab=spend`;

async function layoutOf(page: Page): Promise<string | null> {
  return page.locator("[data-ui-layout]").first().getAttribute("data-ui-layout");
}

async function chooseLayout(page: Page, layoutId: keyof typeof LABELS): Promise<void> {
  await page.getByRole("button", { name: /^Account:/ }).click();
  await page.getByRole("menuitemradio", { name: LABELS[layoutId], exact: true }).click();
  await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
    "data-ui-layout",
    layoutId,
  );
}

test("the account menu has a Layout group with the three layouts and no UI style group", async ({
  page,
}) => {
  await page.goto(`${PATH}?${QUERY}`);
  await page.getByRole("button", { name: /^Account:/ }).click();
  const menu = page.getByRole("menu");
  await expect(menu.getByRole("group", { name: "Layout" })).toBeVisible();
  const radios = menu.getByRole("group", { name: "Layout" }).getByRole("menuitemradio");
  await expect(radios).toHaveText(["Console", "Briefing", "Map"]);
  await expect(menu.getByRole("group", { name: "UI style" })).toHaveCount(0);
  await expect(menu.getByRole("group", { name: "Theme mode" })).toBeVisible();
  await expect(menu.getByRole("group", { name: "Theme pack" })).toBeVisible();
  // Nothing stored: the built-in default, Briefing, is the checked one.
  await expect(menu.getByRole("menuitemradio", { name: "Briefing" })).toBeChecked();
});

for (const target of LAYOUTS) {
  test(`choosing ${LABELS[target]} swaps the shell in place and keeps route, query and domain`, async ({
    page,
  }) => {
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: "Domain" });
    await expect(switcher).toContainText("Finance");
    // The page-load marker is one navigation entry; a switch must not add another.
    await page.evaluate(() => {
      (window as unknown as { __noReload: boolean }).__noReload = true;
    });

    if (target !== "briefing") await chooseLayout(page, target);
    else {
      // Briefing is already the default: go away and come back through the menu.
      await chooseLayout(page, "console");
      await chooseLayout(page, "briefing");
    }

    expect(await layoutOf(page)).toBe(target);
    const url = new URL(page.url());
    expect(url.pathname).toBe(PATH);
    expect(url.searchParams.get("tab")).toBe("spend");
    expect(url.searchParams.get("domain_id")).toBe(DOMAIN_OK);
    await expect(page.getByRole("combobox", { name: "Domain" })).toContainText("Finance");
    expect(
      await page.evaluate(() => (window as unknown as { __noReload?: boolean }).__noReload),
    ).toBe(true);
    expect(await page.evaluate(() => performance.getEntriesByType("navigation").length)).toBe(1);
    // Focus moves to the main landmark of the new shell.
    await expect(page.getByRole("main")).toBeFocused();
    // The same page renders in the new shell.
    await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toBeVisible();
    // The choice is stored under the existing ns.theme key.
    const stored = await page.evaluate(() => window.localStorage.getItem("ns.theme"));
    expect(JSON.parse(stored ?? "{}")).toMatchObject({ layoutId: target });
  });

  test(`a reload restores ${LABELS[target]}`, async ({ page }) => {
    await page.goto(`${PATH}?${QUERY}`);
    await chooseLayout(page, target === "briefing" ? "console" : target);
    if (target === "briefing") await chooseLayout(page, "briefing");
    await page.reload();
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe(target);
  });
}

test("there is no navigation entry for layouts in any layout", async ({ page }) => {
  await page.goto(`${PATH}?${QUERY}`);
  for (const layoutId of LAYOUTS) {
    await chooseLayout(page, layoutId);
    const nav = page.getByRole("navigation", { name: "Primary" });
    await expect(nav).toBeVisible();
    await expect(nav.getByRole("link", { name: /layout/i })).toHaveCount(0);
    await expect(nav.getByRole("button", { name: /layout/i })).toHaveCount(0);
  }
});

test.describe("what an older stored record resolves to", () => {
  async function seedRecord(page: Page, record: Record<string, string>): Promise<void> {
    await page.addInitScript((value) => {
      window.localStorage.setItem("ns.theme", JSON.stringify(value));
    }, record);
  }

  test("an old ops-console style maps once to Console and is not rewritten", async ({ page }) => {
    await seedRecord(page, { styleId: "ops-console" });
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe("console");
    const stored = await page.evaluate(() => window.localStorage.getItem("ns.theme"));
    expect(JSON.parse(stored ?? "{}")).toEqual({ styleId: "ops-console" });
  });

  test("an old enterprise-fluent style maps once to Briefing", async ({ page }) => {
    await seedRecord(page, { styleId: "enterprise-fluent" });
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe("briefing");
  });

  test("a stored layoutId wins over an old style", async ({ page }) => {
    await seedRecord(page, { styleId: "ops-console", layoutId: "map" });
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe("map");
  });

  test("a stored classic (interim build) falls back to Briefing without an error", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await seedRecord(page, { layoutId: "classic", styleId: "ops-console" });
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe("briefing");
    expect(errors).toEqual([]);
    // The menu still works from there.
    await chooseLayout(page, "console");
    expect(await layoutOf(page)).toBe("console");
  });

  test("an unknown stored layout is ignored", async ({ page }) => {
    await seedRecord(page, { layoutId: "dashboard" });
    await page.goto(`${PATH}?${QUERY}`);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await layoutOf(page)).toBe("briefing");
  });
});
