import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { LAYOUTS, openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES, type RouteSample } from "../a11y/route-samples.ts";

// PRP-142 item 11: the usability rules, checked on every route of the admin and platform family
// in each of the three layouts. One page per route and layout; no request is mocked beyond what
// the sample's persona needs. The rules are the PRP's: one h1, names before ids, one sentence at
// the top of a page, no "unknown" KPI, no "unavailable" while loading, no row of admin text links.

const FAMILY = [
  /^\/admin\//,
  /^\/deploy(\/|$)/,
  /^\/mcp-admin(\/|$)/,
  /^\/sandbox$/,
  /^\/workspaces\//,
];

const SAMPLES: readonly RouteSample[] = ROUTE_SAMPLES.filter((s) =>
  FAMILY.some((re) => re.test(s.pattern)),
);

/** `<cloud>:<customer>:<deployment>:...` as the product writes canonical ids. */
const CANONICAL_ID = /\b(?:commercial|government|aws|gcp|onprem|azure):[\w.-]+:[\w.-]+:[\w:./-]+/i;

interface PageFacts {
  readonly h1Count: number;
  readonly idsOutsideSlot: readonly string[];
  readonly summary: string | null;
  readonly kpiTexts: readonly string[];
  readonly unavailable: readonly string[];
  readonly tabRows: number;
}

/** Everything the rules need, read in one pass over what is visible. */
async function readFacts(page: Page): Promise<PageFacts> {
  return page.evaluate((idSource) => {
    const idPattern = new RegExp(idSource, "i");
    const visible = (el: Element | null): boolean => {
      if (el === null) return false;
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") return false;
      return el.getClientRects().length > 0;
    };
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const idsOutsideSlot: string[] = [];
    const unavailable: string[] = [];
    for (let n = walker.nextNode(); n !== null; n = walker.nextNode()) {
      const parent = n.parentElement;
      if (parent === null || parent.closest("script,style,[data-tabster-dummy]") !== null) continue;
      if (!visible(parent)) continue;
      const text = n.textContent ?? "";
      if (idPattern.test(text) && parent.closest('[data-slot="entity-id"]') === null) {
        idsOutsideSlot.push(text.trim().slice(0, 120));
      }
      if (/unavailable/i.test(text)) unavailable.push(text.trim().slice(0, 120));
    }
    const h1 = document.querySelector("h1");
    const header = h1?.closest('[data-slot="page-header"]') ?? null;
    const summaryEl = header?.querySelector('[data-slot="page-summary"]') ?? null;
    return {
      h1Count: document.querySelectorAll("h1").length,
      idsOutsideSlot,
      summary: header === null ? null : (summaryEl?.textContent ?? ""),
      kpiTexts: Array.from(document.querySelectorAll('[data-slot="kpi-card"]')).map(
        (el) => el.textContent ?? "",
      ),
      unavailable,
      tabRows:
        document.querySelectorAll('[data-testid="admin-tabs"]').length +
        document.querySelectorAll('nav[aria-label="Admin areas"]').length,
    };
  }, CANONICAL_ID.source);
}

for (const layout of LAYOUTS) {
  test.describe(`admin and platform pages in the ${layout} layout`, () => {
    for (const sample of SAMPLES) {
      test(`${sample.name} (${sample.pattern})`, async ({ page }) => {
        await seedPreferences(page, { mode: "light", layoutId: layout });
        await openSample(page, sample);

        await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
          "data-ui-layout",
          layout,
        );
        const facts = await readFacts(page);

        expect(facts.h1Count, "exactly one h1").toBe(1);
        expect(facts.idsOutsideSlot, "canonical ids outside data-slot=entity-id").toEqual([]);
        if (facts.summary !== null) {
          expect(facts.summary.length, "page summary length").toBeLessThanOrEqual(160);
          expect(facts.summary, "page summary is one sentence").not.toMatch(/[.!?]\s+\S/);
        }
        for (const text of facts.kpiTexts) {
          expect(text.toLowerCase(), "KPI tile text").not.toContain("unknown");
        }
        // The capability matrix reports availability as data ("unavailable" is a value there).
        if (sample.pattern !== "/deploy/capabilities") {
          expect(facts.unavailable, "visible 'unavailable'").toEqual([]);
        }
        expect(facts.tabRows, "the old row of admin text links").toBe(0);
      });
    }
  });
}
