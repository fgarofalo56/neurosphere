import type { Locator, Page } from "@playwright/test";
import { expect } from "../../e2e-support/fixtures.ts";
import { type LayoutChoice } from "./axe-aggregate.ts";

// PRP-142 item 12: how a browser spec reaches "every page" in each layout. The three shells draw
// the same navigation model (AllPagesNav) in different places:
//   - Briefing: the "All pages" button in the top bar opens a modal sheet (dialog "All pages");
//   - Map: "Browse all pages" under the task rail opens a modal drawer (dialog "All pages");
//   - Console: the Primary navigation holds an icon rail (one button per area) and the page list
//     of the chosen area, always visible.
// A spec that is about a page, not the chrome, never needs these.

export const PRIMARY = { name: "Primary" } as const;

/** The control that opens the page list in Briefing and Map; Console has none. */
function openerOf(page: Page, layoutId: LayoutChoice): Locator | undefined {
  if (layoutId === "briefing") {
    return page
      .getByRole("navigation", PRIMARY)
      .getByRole("button", { name: /^(All pages|Menu)$/ });
  }
  if (layoutId === "map") {
    return page.getByRole("navigation", PRIMARY).getByRole("button", { name: "Browse all pages" });
  }
  return undefined;
}

/** The dialog that holds the page list (Briefing, Map). */
export function pageListDialog(page: Page): Locator {
  return page.getByRole("dialog", { name: /^(All pages|Menu)$/ });
}

/**
 * The element that holds the grouped page list, with the list open. For Console `area` picks the
 * rail area first (a Console page list shows one area at a time); the others show every area.
 */
export async function openPageList(
  page: Page,
  layoutId: LayoutChoice,
  area?: string,
): Promise<Locator> {
  if (layoutId === "console") {
    const nav = page.getByRole("navigation", PRIMARY);
    if (area !== undefined) {
      await page.locator(`[data-rail-area="${area}"]`).click();
    }
    return nav.locator('[data-slot="console-page-list"]');
  }
  const dialog = pageListDialog(page);
  if (!(await dialog.isVisible())) {
    const opener = openerOf(page, layoutId);
    if (opener === undefined) throw new Error(`no page list opener for ${layoutId}`);
    await opener.click();
  }
  await expect(dialog).toBeVisible();
  return dialog;
}

/** Closes the Briefing sheet or the Map drawer (a no-op in Console, where the list is inline). */
export async function closePageList(page: Page, layoutId: LayoutChoice): Promise<void> {
  if (layoutId === "console") return;
  const dialog = pageListDialog(page);
  if (await dialog.isVisible()) {
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  }
}

/** Opens `linkName` (a page) through the layout's page list and waits for the route to change. */
export async function goToPage(
  page: Page,
  layoutId: LayoutChoice,
  group: string,
  linkName: string,
): Promise<void> {
  const list = await openPageList(page, layoutId, group);
  const header = list.getByRole("button", { name: group, exact: true });
  if ((await header.getAttribute("aria-expanded")) === "false") await header.click();
  await list.getByRole("link", { name: linkName, exact: true }).click();
}

/**
 * Tab stops before the first element in `main`, measured on /map/table in each layout (skip link,
 * header controls, navigation). Briefing: skip link, wordmark link, six top-bar links, ... 9;
 * Map: skip link, header search and controls, five task links, "Browse all pages" ... 11;
 * Console: skip link, header, the one rail stop and the current area's page list ... 14.
 * A page that adds navigation stops fails its keyboard spec on purpose: raise a number here only
 * with the reason.
 */
export const CHROME_TAB_STOPS: Record<LayoutChoice, number> = {
  console: 14,
  briefing: 9,
  map: 11,
};

/** Presses of Tab a keyboard walk may take: the layout's chrome, the page's own stops, a margin. */
export function tabBudget(layoutId: LayoutChoice, pageStops: number): number {
  const margin = 6;
  return CHROME_TAB_STOPS[layoutId] + pageStops + margin;
}

/** Asserts that the layout's page list holds the link `linkName` in `group` (a navigation entry). */
export async function expectNavLink(
  page: Page,
  layoutId: LayoutChoice,
  group: string,
  linkName: string | RegExp,
  exact = true,
): Promise<void> {
  const list = await openPageList(page, layoutId, group);
  await expect(list.getByRole("link", { name: linkName, exact })).toBeVisible();
}
