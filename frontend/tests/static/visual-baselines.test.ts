import { existsSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { MAX_BASELINES, visualMatrix } from "../e2e/visual/visual-matrix";

/**
 * PRP-142 item 12: the visual baselines are the matrix in `tests/e2e/visual/visual-matrix.ts`, no
 * more and no fewer. The images are generated on Linux in the pinned Playwright image
 * (`node scripts/update-visual-baselines.mjs`); this test only counts files, it renders nothing.
 */
const FRONTEND_ROOT = resolve(import.meta.dirname, "..", "..");
const SHOTS = join(FRONTEND_ROOT, "tests", "e2e", "visual", "__screenshots__");

function imagesOnDisk(): string[] {
  return existsSync(SHOTS) ? readdirSync(SHOTS).filter((f) => f.endsWith(".png")) : [];
}

describe("visual baseline matrix", () => {
  const expected = visualMatrix();

  it("is 105 distinct images and stays within the cap", () => {
    expect(expected).toHaveLength(105);
    expect(new Set(expected.map((s) => s.file)).size).toBe(expected.length);
    expect(expected.length).toBeLessThanOrEqual(MAX_BASELINES);
  });

  it("covers every layout with every kind of shot", () => {
    for (const layout of ["console", "briefing", "map"]) {
      const mine = expected.filter((s) => s.layout === layout);
      expect(mine.filter((s) => s.kind === "full")).toHaveLength(26);
      expect(mine.filter((s) => s.kind === "smoke")).toHaveLength(5);
      expect(mine.filter((s) => s.kind === "high-contrast")).toHaveLength(1);
      expect(mine.filter((s) => s.kind === "first-run")).toHaveLength(2);
      expect(mine.filter((s) => s.kind === "narrow")).toHaveLength(1);
    }
  });

  it("has exactly one image file per matrix entry and no extra file", () => {
    const onDisk = imagesOnDisk().sort();
    const want = expected.map((s) => s.file).sort();
    expect(onDisk.length).toBeLessThanOrEqual(MAX_BASELINES);
    const missing = want.filter((f) => !onDisk.includes(f));
    const stale = onDisk.filter((f) => !want.includes(f));
    expect({ missing, stale }).toEqual({ missing: [], stale: [] });
  });
});
