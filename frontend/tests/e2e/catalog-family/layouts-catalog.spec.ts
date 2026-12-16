import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { seedPreferences, openSample } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES } from "../a11y/route-samples.ts";

// PRP-142 item 9: the catalog family in each of the three layouts. Runs over the family's route
// samples and checks the rules every family shares: the layout is applied, one h1, names lead
// (no canonical id outside a `data-slot="entity-id"` element), a one-sentence page top, no
// "unknown" KPI and no "unavailable" status text on a settled page.

const LAYOUT_IDS = ["console", "briefing", "map"] as const;
const SUMMARY_MAX = 160;

const FAMILY = ROUTE_SAMPLES.filter(
  (sample) => sample.pattern === "/catalog" || sample.pattern.startsWith("/catalog/"),
);

interface PageFacts {
  readonly canonicalIds: readonly string[];
  readonly summaryLength: number;
  readonly headerParagraphs: number;
  readonly kpiTexts: readonly string[];
  readonly unavailable: readonly string[];
}

/** Reads the visible page once; the checks below only compare the facts. */
async function readFacts(page: Page): Promise<PageFacts> {
  return page.evaluate(() => {
    // <cloud>:<customer>:<deployment>:<rest>, as in the canonical ids of the catalog.
    const canonical = /[a-z][a-z0-9_-]*:[^\s:]+:[^\s:]+:[^\s]+/g;
    const main = document.querySelector("main") ?? document.body;
    const visible = (el: Element | null): boolean => {
      for (let node = el; node !== null; node = node.parentElement) {
        const style = window.getComputedStyle(node);
        if (style.display === "none" || style.visibility === "hidden") return false;
      }
      return true;
    };
    const ids: string[] = [];
    const unavailable: string[] = [];
    const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n !== null; n = walker.nextNode()) {
      const parent = n.parentElement;
      const text = n.textContent ?? "";
      if (parent === null || text.trim() === "" || !visible(parent)) continue;
      if (["SCRIPT", "STYLE", "NOSCRIPT"].includes(parent.tagName)) continue;
      if (/unavailable/i.test(text)) unavailable.push(text.trim());
      if (parent.closest('[data-slot="entity-id"]') !== null) continue;
      for (const match of text.match(canonical) ?? []) ids.push(match);
    }
    const h1 = main.querySelector("h1");
    const header = h1?.closest('[data-slot="page-header"]') ?? null;
    const summary = header?.querySelector('[data-slot="page-summary"]') ?? null;
    return {
      canonicalIds: ids,
      summaryLength: summary?.textContent.length ?? 0,
      headerParagraphs: header?.querySelectorAll("p").length ?? 0,
      kpiTexts: Array.from(document.querySelectorAll('[data-slot="kpi-card"]')).map(
        (el) => el.textContent,
      ),
      unavailable,
    };
  });
}

for (const layout of LAYOUT_IDS) {
  test.describe(`catalog family in the ${layout} layout`, () => {
    for (const sample of FAMILY) {
      test(`${sample.name} (${sample.pattern})`, async ({ page }) => {
        await seedPreferences(page, { mode: "light", layoutId: layout });
        await openSample(page, sample);

        await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
          "data-ui-layout",
          layout,
        );
        await expect(page.locator("h1")).toHaveCount(1);

        const facts = await readFacts(page);
        expect(facts.canonicalIds, "canonical ids outside an entity-id slot").toEqual([]);
        expect(facts.summaryLength).toBeLessThanOrEqual(SUMMARY_MAX);
        expect(facts.headerParagraphs, "page top holds one sentence, no paragraphs").toBe(0);
        for (const text of facts.kpiTexts) {
          expect(text.toLowerCase()).not.toContain("unknown");
        }
        expect(facts.unavailable, "no pending status reads unavailable").toEqual([]);
      });
    }
  });
}
