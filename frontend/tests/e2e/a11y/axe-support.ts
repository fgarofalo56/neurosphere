import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect } from "../../e2e-support/fixtures.ts";
import {
  A11Y_TAGS,
  type AxeRecord,
  type Impact,
  type LayoutChoice,
  type Mode,
  RECORD_DIR,
  type StyleId,
  type ViolationRecord,
} from "./axe-aggregate.ts";
import type { RouteSample } from "./route-samples.ts";

// PRP-24 item 3: shared axe plumbing. Automated axe is necessary, not sufficient: it proves the
// absence of the machine-detectable failures below, nothing about conformance. See
// docs/accessibility/README.md.

// Types, constants and the aggregate writer live in axe-aggregate.ts (no test fixtures, so the
// run-level global-teardown.ts can load it); re-exported so spec imports stay unchanged.
export {
  A11Y_TAGS,
  ALL_IMPACTS,
  type AxeRecord,
  type Impact,
  LAYOUTS,
  type LayoutChoice,
  MODES,
  type Mode,
  PACKS,
  RESULTS_FILE,
  STYLES,
  type StyleId,
  type ViolationRecord,
} from "./axe-aggregate.ts";

/**
 * Fluent UI's Tabster injects 1px aria-hidden focus sentinels (`<i tabindex="0" aria-hidden>`)
 * that axe reports as aria-hidden-focus, intermittently, on any page with a focus mover or menu.
 * This is the same, narrowly scoped exclusion overview.spec.ts, shell.spec.ts and copilot.spec.ts
 * already use. Nothing else is excluded. Recorded in docs/accessibility/remediation-log.md.
 */
export const TABSTER_SENTINEL = "[data-tabster-dummy]";

/** Seeds the persisted theme and sandbox preferences before any page script runs. */
export async function seedPreferences(
  page: Page,
  opts: {
    mode: Mode;
    packId?: string;
    styleId?: StyleId;
    layoutId?: LayoutChoice;
    sandbox?: boolean;
  },
): Promise<void> {
  await page.addInitScript(
    (p) => {
      const stored: Record<string, string> = { packId: p.packId, themeName: p.mode };
      if (p.styleId) stored["styleId"] = p.styleId;
      // A stored style without a layout maps once to that style's layout (ops-console to Console,
      // enterprise-fluent to Briefing); nothing stored resolves to the default, Briefing.
      if (p.layoutId) stored["layoutId"] = p.layoutId;
      window.localStorage.setItem("ns.theme", JSON.stringify(stored));
      if (p.sandbox) {
        window.localStorage.setItem(
          "ns.sandbox-mode",
          JSON.stringify({ state: { enabled: true }, version: 0 }),
        );
      }
    },
    {
      mode: opts.mode,
      packId: opts.packId ?? "default",
      styleId: opts.styleId ?? "",
      layoutId: opts.layoutId ?? "",
      sandbox: opts.sandbox ?? false,
    },
  );
}

/** Opens the sample and waits for the state the page settles in. */
export async function openSample(
  page: Page,
  sample: RouteSample,
  layoutId?: LayoutChoice,
): Promise<void> {
  if (sample.persona) {
    // The stub session carries the Viewer role and the mock API reads the caller's role from the
    // fake token suffix (stubMsal.ts), so the sample's persona is applied by rewriting the bearer
    // on every API call, the same way audit.spec.ts does for /audit. Registered before navigation.
    const token = `ns-e2e-fake-token.${sample.persona.charAt(0).toUpperCase()}${sample.persona.slice(1)}`;
    // fallback, not continue: a route a spec registered before opening the sample still applies.
    await page.route("**/api/v1/**", (route) =>
      route.fallback({
        headers: { ...route.request().headers(), authorization: `Bearer ${token}` },
      }),
    );
  }
  await page.goto(sample.url);
  await expect(page.locator(sample.ready).first()).toBeVisible({ timeout: 30_000 });
  await page.waitForLoadState("networkidle");
  if (layoutId !== undefined) {
    await expect(page.locator("[data-ui-layout]").first()).toHaveAttribute(
      "data-ui-layout",
      layoutId,
    );
  }
  if (sample.persona === "auditor" && sample.pattern === "/audit") {
    // Without the persona the page settles in the ForbiddenState, which also has an h1.
    await expect(page.getByTestId("forbidden-state")).toHaveCount(0);
    await expect(page.getByTestId("audit-row").first()).toBeVisible();
  }
}

export interface AnalyzeOutcome {
  readonly violations: ViolationRecord[];
  readonly counts: Record<Impact, number>;
  /** True when axe reached nodes inside an iframe (multi-part targets). */
  readonly analyzedFrames: boolean;
}

export async function analyze(page: Page): Promise<AnalyzeOutcome> {
  const results = await new AxeBuilder({ page })
    .withTags([...A11Y_TAGS])
    .exclude(TABSTER_SENTINEL)
    .analyze();
  const counts: Record<Impact, number> = { critical: 0, serious: 0, moderate: 0, minor: 0 };
  const violations = results.violations.map((v): ViolationRecord => {
    const impact = (v.impact ?? "minor") as Impact;
    counts[impact] += 1;
    return {
      id: v.id,
      impact,
      help: v.help,
      nodes: v.nodes.length,
      targets: v.nodes.map((n) => n.target.map(String).join(" >>> ")),
    };
  });
  const analyzedFrames = [...results.passes, ...results.violations, ...results.incomplete].some(
    (r) => r.nodes.some((n) => n.target.length > 1),
  );
  return { violations, counts, analyzedFrames };
}

export function record(rec: AxeRecord): void {
  mkdirSync(RECORD_DIR, { recursive: true });
  const key = [
    rec.kind,
    rec.pattern,
    rec.name,
    rec.mode,
    rec.packId,
    rec.styleId ?? "",
    // Appended only when a layout was seeded, so the keys of existing records are unchanged.
    ...(rec.layoutId === undefined ? [] : [rec.layoutId]),
    rec.sandboxMode,
  ]
    .join("__")
    .replace(/[^A-Za-z0-9_.-]+/g, "-");
  writeFileSync(join(RECORD_DIR, `${key}.json`), JSON.stringify(rec));
}

export function blocking(violations: readonly ViolationRecord[]): ViolationRecord[] {
  return violations.filter((v) => v.impact === "serious" || v.impact === "critical");
}

/** Readable failure text: rule id, impact and the target selectors. */
export function describeBlocking(violations: readonly ViolationRecord[]): string {
  return blocking(violations)
    .map((v) => `${v.impact} ${v.id}: ${v.help}\n    ${v.targets.slice(0, 6).join("\n    ")}`)
    .join("\n");
}
