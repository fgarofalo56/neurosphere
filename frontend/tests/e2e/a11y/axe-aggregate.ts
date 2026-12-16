import { readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// The axe record types, constants and the run-level aggregate writer. Node built-ins only, so
// global-teardown.ts can load it in the runner process without the test fixtures that
// axe-support.ts pulls in. axe-support.ts re-exports everything here.

export const A11Y_TAGS = [
  "wcag2a",
  "wcag2aa",
  "wcag21a",
  "wcag21aa",
  "wcag22aa",
  "section508",
] as const;

export const MODES = ["light", "dark", "high-contrast"] as const;
export type Mode = (typeof MODES)[number];
export const PACKS = ["default", "sample-agency"] as const;
/** PRP-30 UI styles; enterprise-fluent is the built-in default. */
export const STYLES = ["enterprise-fluent", "ops-console"] as const;
export type StyleId = (typeof STYLES)[number];
/**
 * PRP-142 layouts (Console, Briefing, Map). Seeded as `layoutId` in ns.theme; with none seeded the
 * built-in default (Briefing) applies, and a seeded `styleId` maps once to its layout.
 */
export const LAYOUTS = ["console", "briefing", "map"] as const;
export type LayoutChoice = (typeof LAYOUTS)[number];

export type Impact = "critical" | "serious" | "moderate" | "minor";

export interface ViolationRecord {
  readonly id: string;
  readonly impact: string;
  readonly help: string;
  readonly nodes: number;
  readonly targets: readonly string[];
}

export interface AxeRecord {
  readonly kind: "route" | "sandbox" | "theme" | "special";
  readonly pattern: string;
  readonly name: string;
  readonly url: string;
  readonly mode: string;
  readonly packId: string;
  /** UI style seeded for this check; absent when none was seeded (built-in default). */
  readonly styleId?: string;
  /** Layout seeded for this check (PRP-142); absent when none was seeded (built-in default). */
  readonly layoutId?: string;
  readonly sandboxMode: boolean;
  readonly counts: Record<Impact, number>;
  readonly violations: readonly ViolationRecord[];
  readonly note?: string;
}

export const OUT_DIR = join(process.cwd(), "test-results", "a11y");
export const RECORD_DIR = join(OUT_DIR, "records");
export const RESULTS_FILE = join(OUT_DIR, "axe-results.json");

export const ALL_IMPACTS: readonly Impact[] = ["critical", "serious", "moderate", "minor"];

/** Folds every per-test record of this run into one machine-readable file (atomic rename). */
export function writeAggregate(): void {
  let files: string[];
  try {
    files = readdirSync(RECORD_DIR).filter((f) => f.endsWith(".json"));
  } catch {
    return;
  }
  const records = files
    .map((f) => JSON.parse(readFileSync(join(RECORD_DIR, f), "utf8")) as AxeRecord)
    .sort((a, b) =>
      `${a.kind}${a.pattern}${a.mode}${a.packId}${a.styleId ?? ""}${a.layoutId ?? ""}${a.sandboxMode}`.localeCompare(
        `${b.kind}${b.pattern}${b.mode}${b.packId}${b.styleId ?? ""}${b.layoutId ?? ""}${b.sandboxMode}`,
      ),
    );
  const byImpact: Record<Impact, number> = { critical: 0, serious: 0, moderate: 0, minor: 0 };
  const rules: Record<string, number> = {};
  for (const r of records) {
    for (const i of ALL_IMPACTS) byImpact[i] += r.counts[i];
    for (const v of r.violations) rules[v.id] = (rules[v.id] ?? 0) + 1;
  }
  const summary = {
    generatedAt: new Date().toISOString(),
    tags: A11Y_TAGS,
    modes: MODES,
    packs: PACKS,
    styles: STYLES,
    layouts: LAYOUTS,
    totals: {
      checks: records.length,
      routes: new Set(records.filter((r) => r.kind === "route").map((r) => r.pattern)).size,
      byImpact,
      ruleIds: rules,
    },
    records,
  };
  const tmp = join(OUT_DIR, `axe-results.${process.pid}.tmp`);
  writeFileSync(tmp, JSON.stringify(summary, null, 2));
  renameSync(tmp, RESULTS_FILE);
}
