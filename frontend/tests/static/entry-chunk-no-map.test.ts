import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";

// Reads built files; a loaded machine or CI shard can exceed the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

/**
 * PRP-142 item 3: the map renderer (sigma, graphology, features/map/renderer) is lazy. On a
 * production build the entry chunk, and every chunk the entry loads statically, must not contain
 * it. `dist/bundle-report.json` (written by the build, see scripts/bundle-report.mjs) lists the
 * emitted files but not their contents, so the check reads the entry script named by
 * `dist/index.html` and follows its static imports and modulepreload links.
 *
 * Run it after `pnpm --filter @neurosphere/frontend build`; without a build it is skipped.
 */

const DIST = resolve(import.meta.dirname, "..", "..", "dist");
const REPORT = join(DIST, "bundle-report.json");
const INDEX = join(DIST, "index.html");
const hasBuild = existsSync(REPORT) && existsSync(INDEX);

if (!hasBuild) {
  console.warn(
    `entry-chunk-no-map: SKIPPED, no production build at ${DIST} (run "pnpm --filter @neurosphere/frontend build" first)`,
  );
}

/** Markers of the renderer stack in minified output (sigma keeps its name in messages). */
const MARKERS: readonly RegExp[] = [/sigma/i, /graphology/i, /features\/map\/renderer/];

function assetPath(href: string): string {
  return join(DIST, href.replace(/^\//, ""));
}

/** Files the entry loads on first paint: the script, its preloads and their static imports. */
function entryChunks(): string[] {
  const html = readFileSync(INDEX, "utf8");
  const hrefs = [
    ...html.matchAll(/<script[^>]*\ssrc="([^"]+\.js)"/g),
    ...html.matchAll(/<link[^>]*rel="modulepreload"[^>]*\shref="([^"]+\.js)"/g),
  ].map((m) => m[1] ?? "");
  const seen = new Set<string>();
  const queue = hrefs.map(assetPath);
  while (queue.length > 0) {
    const file = queue.pop() ?? "";
    if (seen.has(file) || !existsSync(file)) continue;
    seen.add(file);
    const source = readFileSync(file, "utf8");
    // Static imports only: `import ... from"./x.js"` and `export ... from"./x.js"`, never import().
    for (const m of source.matchAll(
      /(?:^|[;}])\s*(?:import|export)[^;()]*?from\s*["']\.\/([^"']+\.js)["']/g,
    )) {
      queue.push(join(DIST, "assets", m[1] ?? ""));
    }
    for (const m of source.matchAll(/^import\s*["']\.\/([^"']+\.js)["']/gm)) {
      queue.push(join(DIST, "assets", m[1] ?? ""));
    }
  }
  return [...seen];
}

describe.skipIf(!hasBuild)("entry chunk has no map renderer", () => {
  it("lists the entry script and no marker of sigma, graphology or the renderer in it", () => {
    const chunks = entryChunks();
    expect(chunks.length).toBeGreaterThan(0);
    expect(chunks.some((f) => /\/index-[^/]+\.js$/.test(f.replace(/\\/g, "/")))).toBe(true);
    for (const file of chunks) {
      const source = readFileSync(file, "utf8");
      for (const marker of MARKERS) {
        expect(marker.test(source), `${file} contains ${marker}`).toBe(false);
      }
    }
  });

  it("the renderer is built, in a chunk the entry does not load", () => {
    const report = JSON.parse(readFileSync(REPORT, "utf8")) as { files: { file: string }[] };
    const entry = new Set(entryChunks());
    const holders = report.files
      .map((f) => join(DIST, f.file))
      .filter((f) => f.endsWith(".js") && !entry.has(f))
      .filter((f) => MARKERS.some((m) => m.test(readFileSync(f, "utf8"))));
    expect(
      holders.length,
      "no chunk holds sigma: the marker scan would prove nothing",
    ).toBeGreaterThan(0);
  });
});
