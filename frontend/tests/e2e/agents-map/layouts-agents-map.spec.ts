import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { type LayoutChoice, openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES } from "../a11y/route-samples.ts";

// PRP-142 item 8: the agents-and-map family follows the usability rules in every layout. The
// checks are plain DOM reads so they cannot drift from what a person sees. The map canvas is
// drawn by the renderer and is out of scope for the canonical-id rule.

const FAMILY_PATTERNS = [
  "/map",
  "/map/table",
  "/replay/traces",
  "/recommendations",
  "/recommendations/find",
  "/recommendations/detail",
  "/quality",
  "/evaluations",
] as const;

const LAYOUT_CHOICES: readonly LayoutChoice[] = ["console", "briefing", "map"];

/** `<cloud>:<customer>:<deployment>:...`; times such as 10:00:00 do not match (they start with a digit). */
const CANONICAL_ID = /\b[a-z][a-z0-9-]*:[a-z0-9][\w.-]*:[a-z0-9][\w.-]*:[\w./:+-]+/i;

const samples = ROUTE_SAMPLES.filter((s) =>
  (FAMILY_PATTERNS as readonly string[]).includes(s.pattern),
);

interface DomFacts {
  readonly h1Count: number;
  readonly canonicalLeaks: readonly string[];
  readonly pageTopText: string;
  readonly kpiTexts: readonly string[];
  readonly bodyText: string;
}

/** Reads the facts under test in one round trip. */
async function readFacts(page: Page, canonicalSource: string): Promise<DomFacts> {
  return page.evaluate((source) => {
    const canonical = new RegExp(source, "i");
    const isVisible = (el: Element): boolean => {
      const html = el as HTMLElement;
      return typeof html.checkVisibility === "function" ? html.checkVisibility() : true;
    };
    const leaks: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (parent === null || parent.closest('[data-slot="entity-id"]') !== null) continue;
      if (parent.closest("script, style, canvas, [aria-hidden='true']") !== null) continue;
      if (!isVisible(parent)) continue;
      const text = node.textContent ?? "";
      if (canonical.test(text)) leaks.push(text.trim().slice(0, 120));
    }
    // Between the h1 and the first content region: the text block of the page header, minus the
    // h1 itself. Page actions sit beside the block, not inside it.
    const header = document.querySelector('main [data-slot="page-header"]');
    const block = header?.firstElementChild ?? null;
    const h1 = block?.querySelector("h1") ?? null;
    const pageTop = Array.from(block?.childNodes ?? [])
      .filter((n) => n !== h1)
      .map((n) => n.textContent ?? "")
      .join(" ")
      .trim();
    return {
      h1Count: document.querySelectorAll("h1").length,
      canonicalLeaks: leaks,
      pageTopText: pageTop,
      kpiTexts: Array.from(document.querySelectorAll('[data-slot="kpi-card"]')).map(
        (el) => (el as HTMLElement).innerText,
      ),
      bodyText: document.body.innerText,
    };
  }, canonicalSource);
}

for (const sample of samples) {
  for (const layout of LAYOUT_CHOICES) {
    test(`${sample.name} follows the page rules in the ${layout} layout`, async ({ page }) => {
      await seedPreferences(page, { mode: "light", layoutId: layout });
      await openSample(page, sample);

      await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
        "data-ui-layout",
        layout,
      );
      const facts = await readFacts(page, CANONICAL_ID.source);

      expect(facts.h1Count, "exactly one h1").toBe(1);
      expect(facts.canonicalLeaks, "no canonical id outside an entity-id slot").toEqual([]);
      expect(
        facts.pageTopText.length,
        `page top is at most 160 characters: "${facts.pageTopText}"`,
      ).toBeLessThanOrEqual(160);
      for (const tile of facts.kpiTexts) {
        expect(tile.toLowerCase(), "no KPI tile says unknown").not.toContain("unknown");
      }
      expect(facts.bodyText, "no visible 'unavailable'").not.toMatch(/unavailable/i);
    });
  }
}

test("the map page and the table link to each other", async ({ page }) => {
  const map = ROUTE_SAMPLES.find((s) => s.pattern === "/map");
  const table = ROUTE_SAMPLES.find((s) => s.pattern === "/map/table");
  if (map === undefined || table === undefined) throw new Error("map samples are missing");
  await seedPreferences(page, { mode: "light", layoutId: "briefing" });
  await openSample(page, map);
  await page.getByRole("link", { name: "View as table" }).click();
  await expect(page).toHaveURL(/\/map\/table\?/);
  await expect(page.getByRole("link", { name: "View as map" })).toBeVisible();
});
