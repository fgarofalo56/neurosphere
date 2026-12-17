import type { Locator, Page } from "@playwright/test";
import { expect, test } from "../e2e-support/fixtures.ts";
import { STUB_ROLES_STORAGE_KEY } from "../e2e-support/stubMsal.ts";
import { DOMAIN_OK } from "../mock-api/server.ts";
import { LAYOUTS, seedPreferences } from "./a11y/axe-support.ts";

// Issue 560: two header defects seen on the hosted site as a person who holds every role.
//   - Briefing: the "All pages" button was drawn over the "Domain" label at about 1450 px wide,
//     because the account label is long with five roles and the bar was told never to wrap.
//   - Map: the home page opened scrolled by the header height, with the domain control and the
//     account menu above the viewport.
// The rules here hold for every layout: header controls never overlap or leave the viewport, and
// a page opens at the top.

const EVERY_ROLE = ["Viewer", "Analyst", "Steward", "Admin", "Auditor"];
const HOME = `/?domain_id=${encodeURIComponent(DOMAIN_OK)}`;
const WIDTHS = [1280, 1366, 1450, 1920];
const LAYOUT_LABELS = { console: "Console", briefing: "Briefing", map: "Map" } as const;

interface Box {
  readonly name: string;
  readonly left: number;
  readonly right: number;
  readonly top: number;
  readonly bottom: number;
}

async function boxOf(name: string, locator: Locator): Promise<Box> {
  await expect(locator, `${name} is visible`).toBeVisible();
  const box = await locator.boundingBox();
  if (box === null) throw new Error(`${name} has no box`);
  return {
    name,
    left: box.x,
    right: box.x + box.width,
    top: box.y,
    bottom: box.y + box.height,
  };
}

/** Pairs of boxes that share any pixel (touching edges do not count). */
function overlaps(boxes: readonly Box[]): string[] {
  const found: string[] = [];
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i] as Box;
      const b = boxes[j] as Box;
      const apart =
        a.right <= b.left + 0.5 ||
        b.right <= a.left + 0.5 ||
        a.bottom <= b.top + 0.5 ||
        b.bottom <= a.top + 0.5;
      if (!apart) found.push(`${a.name} overlaps ${b.name}`);
    }
  }
  return found;
}

async function openHomeAsEveryRole(page: Page, layoutId: (typeof LAYOUTS)[number]): Promise<void> {
  await seedPreferences(page, { mode: "light", layoutId });
  await page.addInitScript(
    ([key, roles]) => window.localStorage.setItem(key as string, JSON.stringify(roles)),
    [STUB_ROLES_STORAGE_KEY, EVERY_ROLE] as const,
  );
  await page.goto(HOME);
  await expect(page.locator("main h1").first()).toBeVisible({ timeout: 30_000 });
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
    "data-ui-layout",
    layoutId,
  );
}

for (const layoutId of LAYOUTS) {
  for (const width of WIDTHS) {
    test(`${layoutId} header at ${String(width)} px: controls do not overlap or leave the viewport`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width, height: 900 });
      await openHomeAsEveryRole(page, layoutId);
      const header = page.locator("header").first();
      // In the HTML report, so a person can look at the bar a box check passed. With
      // NS_HEADER_SHOTS set to a directory the pictures are also written there.
      const shotDir = process.env["NS_HEADER_SHOTS"];
      await testInfo.attach(`header-${layoutId}-${String(width)}`, {
        body: await header.screenshot(
          shotDir ? { path: `${shotDir}/header-${layoutId}-${String(width)}.png` } : {},
        ),
        contentType: "image/png",
      });
      const account = header.getByRole("button", { name: /^Account:/ });
      await expect(account).toContainText("Auditor");
      const boxes = [
        await boxOf("Domain label", header.getByText("Domain", { exact: true })),
        await boxOf("Domain control", header.getByRole("combobox")),
        await boxOf("Account button", account),
      ];
      if (layoutId === "briefing") {
        boxes.push(
          await boxOf("All pages button", header.getByRole("button", { name: "All pages" })),
        );
        for (const link of await header.getByRole("navigation").getByRole("link").all()) {
          boxes.push(await boxOf(`top item "${(await link.innerText()).trim()}"`, link));
        }
      }
      expect(overlaps(boxes)).toEqual([]);
      for (const box of boxes) {
        expect(box.left, `${box.name} starts inside the viewport`).toBeGreaterThanOrEqual(0);
        expect(box.right, `${box.name} ends inside the viewport`).toBeLessThanOrEqual(width);
      }
      const pageWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      expect(pageWidth, "the page has no horizontal scroll").toBeLessThanOrEqual(width);
    });
  }

  test(`switching to the ${layoutId} layout leaves the page at the top, with the header in view`, async ({
    page,
  }) => {
    // The hosted defect: after a layout switch the shell moves focus to `main`, and the browser
    // scrolled a tall `main` to the top of the viewport, pushing the header out of view.
    const from = LAYOUTS.find((id) => id !== layoutId) ?? layoutId;
    await page.setViewportSize({ width: 1440, height: 900 });
    await openHomeAsEveryRole(page, from);
    await page.getByRole("button", { name: /^Account:/ }).click();
    await page.getByRole("menuitemradio", { name: LAYOUT_LABELS[layoutId], exact: true }).click();
    await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
      "data-ui-layout",
      layoutId,
    );
    await expect(page.locator("main h1").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("main")).toBeFocused();
    await page.waitForTimeout(500);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    const header = page.locator("header").first();
    await expect(header.getByRole("button", { name: /^Account:/ })).toBeInViewport();
    await expect(header.getByRole("combobox")).toBeInViewport();
  });

  test(`${layoutId} home opens at the top, with the header in view`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openHomeAsEveryRole(page, layoutId);
    // Let anything that scrolls late (a map fitting, a panel focusing itself) do it.
    await page.waitForTimeout(1_000);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    const header = page.locator("header").first();
    await expect(header.getByRole("button", { name: /^Account:/ })).toBeInViewport();
    await expect(header.getByRole("combobox")).toBeInViewport();
  });
}
