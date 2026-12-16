import { expect, test } from "../../e2e-support/fixtures.ts";
import { LAYOUTS, openSample, seedPreferences } from "../a11y/axe-support.ts";
import { ROUTE_SAMPLES } from "../a11y/route-samples.ts";

// PRP-142 item 8: the map page and the table page link to each other. The generic page rules for
// these routes (one h1, no bare canonical id, page top, KPI and empty states) run in
// ../layout-rules.spec.ts over every route sample in every layout.

for (const layoutId of LAYOUTS) {
  test(`the map page and the table link to each other in the ${layoutId} layout`, async ({
    page,
  }) => {
    const map = ROUTE_SAMPLES.find((s) => s.pattern === "/map");
    const table = ROUTE_SAMPLES.find((s) => s.pattern === "/map/table");
    if (map === undefined || table === undefined) throw new Error("map samples are missing");
    await seedPreferences(page, { mode: "light", layoutId });
    await openSample(page, map, layoutId);
    await page.getByRole("link", { name: "View as table" }).click();
    await expect(page).toHaveURL(/\/map\/table\?/);
    await expect(page.getByRole("link", { name: "View as map" })).toBeVisible();
  });
}
