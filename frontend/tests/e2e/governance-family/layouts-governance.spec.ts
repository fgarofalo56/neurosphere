import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { LAYOUTS } from "../a11y/axe-aggregate.ts";
import { openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES, type RouteSample } from "../a11y/route-samples.ts";

// PRP-142 item 10: the Governance family (policies, violations, exceptions, trail, interactions,
// audit, compliance, review, actions, gateways) in each of the three layouts. Every route sample
// of the family opens with the layout seeded, then the family-wide rules hold: the layout is the
// one asked for, one h1, no canonical id outside an id slot, a one-sentence page top, no KPI tile
// that says "unknown", and no visible "unavailable".

const FAMILY_PATTERNS: readonly string[] = [
  "/governance/policies",
  "/governance/policy",
  "/governance/policy/edit",
  "/governance/violations",
  "/governance/violation",
  "/governance/trail",
  "/governance/exceptions",
  "/interactions",
  "/audit",
  "/compliance",
  "/compliance/control",
  "/review",
  "/review/item",
  "/actions",
  "/actions/detail",
  "/actions/propose",
  "/gateways",
  "/gateways/detail",
];

const SAMPLES: readonly RouteSample[] = FAMILY_PATTERNS.map((pattern) => {
  const sample = ROUTE_SAMPLES.find((s) => s.pattern === pattern);
  if (sample === undefined) throw new Error(`no route sample for ${pattern}`);
  return sample;
});

const SUMMARY_MAX = 160;

/** Visible text nodes outside an id slot that look like a canonical id (cloud:customer:deployment:...). */
async function idsOutsideSlot(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const canonical = /\b(?:commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+/i;
    const found: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const text = node.textContent ?? "";
      if (!canonical.test(text)) continue;
      const parent = node.parentElement;
      if (parent === null) continue;
      if (parent.closest('[data-slot="entity-id"]') !== null) continue;
      if (parent.closest("script, style, noscript, select, option, template") !== null) continue;
      if (!parent.checkVisibility()) continue;
      found.push(text.trim().slice(0, 120));
    }
    return found;
  });
}

/** The text between the h1 and the first content region: the header's text column minus the h1. */
async function pageTopText(page: Page): Promise<string> {
  return page.evaluate(() => {
    const h1 = document.querySelector("h1");
    if (h1 === null) return "";
    const header = h1.closest('[data-slot="page-header"]');
    const column = header?.firstElementChild ?? null;
    if (column === null) return "";
    return (column.textContent ?? "").replace(h1.textContent ?? "", "").trim();
  });
}

async function kpiTilesSayingUnknown(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    [...document.querySelectorAll('[data-slot="kpi-card"]')]
      .map((tile) => (tile as HTMLElement).innerText)
      .filter((text) => /unknown/i.test(text)),
  );
}

for (const layout of LAYOUTS) {
  for (const sample of SAMPLES) {
    test(`governance family: ${sample.name} in the ${layout} layout`, async ({ page }) => {
      await seedPreferences(page, { mode: "light", layoutId: layout });
      await openSample(page, sample);

      await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
        "data-ui-layout",
        layout,
      );
      await expect(page.locator("h1")).toHaveCount(1);

      expect(await idsOutsideSlot(page)).toEqual([]);

      const top = await pageTopText(page);
      expect(top.length).toBeLessThanOrEqual(SUMMARY_MAX);

      expect(await kpiTilesSayingUnknown(page)).toEqual([]);

      const visible = await page.locator("body").innerText();
      // Machine reason codes the API returns (for example `rule_kind_unavailable`) are not status text.
      expect(visible.replace(/\b[a-z]+(?:_[a-z]+)+\b/g, "")).not.toMatch(/unavailable/i);
    });
  }
}
