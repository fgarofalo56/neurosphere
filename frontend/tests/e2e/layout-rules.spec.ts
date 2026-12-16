import { expect, test } from "../e2e-support/fixtures.ts";
import { LAYOUTS, openSample, seedPreferences } from "./a11y/axe-support.ts";
import {
  SUMMARY_MAX_CHARS,
  proseUnavailable,
  readPageFacts,
  sentenceCount,
} from "./a11y/page-rules-support.ts";
import { ROUTE_SAMPLES } from "./a11y/route-samples.ts";

// PRP-142 item 12: the usability rules of the PRP over EVERY route sample in EVERY layout, in one
// place (it replaces the five per-family specs, which each carried a private copy of these checks):
//   - the layout marker matches, one h1, one main;
//   - no visible canonical id outside a `data-slot="entity-id"` element;
//   - the page top is one sentence of at most 160 characters;
//   - no KPI tile says "unknown";
//   - no visible "unavailable" other than machine reason codes (snake_case) and the capability data
//     on /deploy/capabilities;
//   - every empty state names a next step: a link or a `data-slot="empty-next-text"`.

for (const layoutId of LAYOUTS) {
  test.describe(`page rules in the ${layoutId} layout`, () => {
    for (const sample of ROUTE_SAMPLES) {
      test(`${sample.name} (${sample.pattern})`, async ({ page }) => {
        await seedPreferences(page, { mode: "light", layoutId });
        await openSample(page, sample, layoutId);
        const facts = await readPageFacts(page);

        expect(facts.layout, "[data-ui-layout] matches the chosen layout").toBe(layoutId);
        expect(facts.h1Count, "exactly one h1").toBe(1);
        expect(facts.mainCount, "exactly one main landmark").toBe(1);
        expect(facts.canonicalLeaks, "no canonical id outside an entity-id slot").toEqual([]);
        expect(
          facts.pageTopText.length,
          `page top is at most ${String(SUMMARY_MAX_CHARS)} characters: "${facts.pageTopText}"`,
        ).toBeLessThanOrEqual(SUMMARY_MAX_CHARS);
        expect(
          sentenceCount(facts.pageTopText),
          `page top is one sentence: "${facts.pageTopText}"`,
        ).toBeLessThanOrEqual(1);
        for (const tile of facts.kpiTexts) {
          expect(tile.toLowerCase(), "no KPI tile says unknown").not.toContain("unknown");
        }
        expect(proseUnavailable(facts, sample.pattern), "no visible 'unavailable'").toEqual([]);
        expect(facts.emptyStatesWithoutNext, "every empty state names a next step").toEqual([]);
      });
    }
  });
}
