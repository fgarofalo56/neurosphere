import { expect, test } from "../../e2e-support/fixtures.ts";
import {
  analyze,
  blocking,
  describeBlocking,
  LAYOUTS,
  MODES,
  openSample,
  PACKS,
  record,
  seedPreferences,
} from "./axe-support.ts";
import { ROUTE_SAMPLES, THEME_MATRIX_PATTERNS } from "./route-samples.ts";

// PRP-24 item 3: every theme pack x light/dark/high-contrast on a representative route set, with
// colour-contrast included (axe runs it in a real browser). Zero serious or critical.

// PRP-142 item 12: the matrix is layouts x modes x packs (3 x 3 x 2 = 18 combinations) on the home
// page and the small fixed set of pages below (6 pages, 108 checks; the old matrix had 72).
const PATTERNS = [...THEME_MATRIX_PATTERNS, "/map"] as const;

for (const pattern of PATTERNS) {
  const sample = ROUTE_SAMPLES.find((s) => s.pattern === pattern);
  if (!sample) throw new Error(`no route sample for ${pattern}`);
  for (const layoutId of LAYOUTS) {
    for (const packId of PACKS) {
      for (const mode of MODES) {
        test(`axe: ${pattern} in layout ${layoutId} pack ${packId} in ${mode}`, async ({
          page,
        }) => {
          await seedPreferences(page, { mode, packId, layoutId });
          await openSample(page, sample, layoutId);
          // The stored preference must have been applied, or the matrix proves nothing.
          const stored = await page.evaluate(() => window.localStorage.getItem("ns.theme"));
          expect(JSON.parse(stored ?? "{}")).toEqual({ packId, themeName: mode, layoutId });
          const { violations, counts } = await analyze(page);
          record({
            kind: "theme",
            pattern,
            name: sample.name,
            url: sample.url,
            mode,
            packId,
            layoutId,
            sandboxMode: false,
            counts,
            violations,
          });
          expect(blocking(violations), describeBlocking(violations)).toEqual([]);
        });
      }
    }
  }
}
