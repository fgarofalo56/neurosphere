// PRP-142 item 12: the visual baseline matrix, as data. visual.spec.ts walks it and
// tests/static/visual-baselines.test.ts counts the image files against it, so a page added here
// without its baselines (or a stale image left behind) fails a test instead of passing silently.
// This module imports no browser code.

export type VisualLayout = "console" | "briefing" | "map";
export type VisualMode = "light" | "dark" | "high-contrast";
export type VisualKind = "full" | "smoke" | "high-contrast" | "first-run" | "narrow";

export const VISUAL_LAYOUTS: readonly VisualLayout[] = ["console", "briefing", "map"];

/** Each layout's preferred mode: the mode its mockup is drawn in and the Full set is shot in. */
export const PREFERRED_MODE: Record<VisualLayout, "light" | "dark"> = {
  console: "dark",
  briefing: "light",
  map: "dark",
};

/** Theme pack `default` only: pack colours are covered by the axe matrix. */
export const VISUAL_PACK = "default";

export const NARROW_WIDTH = 480;
export const WIDE = { width: 1440, height: 900 } as const;

/** The most image files the baseline directory may ever hold (the matrix is 105). */
export const MAX_BASELINES = 110;

export interface VisualPage {
  readonly slug: string;
  readonly pattern: string;
}

/** The Full set: the 23 pages of the single-shell baselines plus the three new governance pages. */
export const FULL_PAGES: readonly VisualPage[] = [
  { slug: "home", pattern: "/" },
  { slug: "cost-dashboard", pattern: "/dashboards/cost" },
  { slug: "map", pattern: "/map" },
  { slug: "map-table", pattern: "/map/table" },
  { slug: "recommendations", pattern: "/recommendations" },
  // PRP-75: Find an agent (pre-search state).
  { slug: "find-agent", pattern: "/recommendations/find" },
  { slug: "actions", pattern: "/actions" },
  // PRP-33 item 7: the gateway observe pages.
  { slug: "gateways", pattern: "/gateways" },
  { slug: "gateway-detail", pattern: "/gateways/detail" },
  // PRP-53: the admin console pages.
  { slug: "admin-identity", pattern: "/admin/identity" },
  { slug: "admin-principal", pattern: "/admin/identity/principal" },
  { slug: "admin-domains", pattern: "/admin/domains" },
  { slug: "admin-system", pattern: "/admin/system" },
  { slug: "admin-audit", pattern: "/admin/audit" },
  // PRP-57: the data-source, pricing and feature pages (the one-time secret dialog is not baselined).
  { slug: "admin-producers", pattern: "/admin/sources/producers" },
  { slug: "admin-connectors", pattern: "/admin/sources/connectors" },
  { slug: "admin-gateways", pattern: "/admin/gateways" },
  { slug: "admin-catalog-import", pattern: "/admin/catalog-import" },
  { slug: "admin-pricing", pattern: "/admin/pricing" },
  { slug: "admin-features", pattern: "/admin/features" },
  { slug: "admin-review-policy", pattern: "/admin/review-policy" },
  // PRP-104 item 6: the interaction explorer, one record open (Viewer: metadata only, no reveal).
  { slug: "interactions", pattern: "/interactions" },
  // PRP-76 item 7: the undeclared-agents triage page (two telemetry drafts, completeness not shown).
  { slug: "catalog-undeclared", pattern: "/catalog/undeclared" },
  // PRP-142: the three pages the layouts add to the set.
  { slug: "catalog", pattern: "/catalog" },
  { slug: "governance-policies", pattern: "/governance/policies" },
  { slug: "governance-violations", pattern: "/governance/violations" },
];

/** The Smoke set: five pages in the OTHER of light and dark, so each layout is seen in both. */
export const SMOKE_SLUGS: readonly string[] = [
  "home",
  "map",
  "catalog",
  "governance-violations",
  "admin-connectors",
];

/** The First run set: the home and Connectors with no source connected. */
export const FIRST_RUN_SLUGS: readonly string[] = ["home", "admin-connectors"];

export interface VisualShot {
  readonly kind: VisualKind;
  readonly layout: VisualLayout;
  readonly mode: VisualMode;
  readonly page: VisualPage;
  /** File name under `__screenshots__`; unique across the matrix. */
  readonly file: string;
  /** No source connected (the first-run state). */
  readonly firstRun: boolean;
  readonly width: number;
}

function otherMode(layout: VisualLayout): "light" | "dark" {
  return PREFERRED_MODE[layout] === "dark" ? "light" : "dark";
}

function pageOf(slug: string): VisualPage {
  const found = FULL_PAGES.find((p) => p.slug === slug);
  if (found === undefined) throw new Error(`visual matrix: unknown page ${slug}`);
  return found;
}

function shot(
  kind: VisualKind,
  layout: VisualLayout,
  mode: VisualMode,
  page: VisualPage,
): VisualShot {
  const prefix = kind === "first-run" ? "first-run-" : kind === "narrow" ? "narrow-" : "";
  return {
    kind,
    layout,
    mode,
    page,
    file: `${layout}-${mode}-${prefix}${page.slug}.png`,
    firstRun: kind === "first-run",
    width: kind === "narrow" ? NARROW_WIDTH : WIDE.width,
  };
}

/**
 * 105 baselines: Full 26 x 3 = 78, Smoke 5 x 3 = 15, High contrast home x 3 = 3, First run
 * 2 x 3 = 6, Narrow home x 3 = 3.
 */
export function visualMatrix(): readonly VisualShot[] {
  const out: VisualShot[] = [];
  for (const layout of VISUAL_LAYOUTS) {
    for (const page of FULL_PAGES) out.push(shot("full", layout, PREFERRED_MODE[layout], page));
  }
  for (const layout of VISUAL_LAYOUTS) {
    for (const slug of SMOKE_SLUGS)
      out.push(shot("smoke", layout, otherMode(layout), pageOf(slug)));
  }
  for (const layout of VISUAL_LAYOUTS) {
    out.push(shot("high-contrast", layout, "high-contrast", pageOf("home")));
  }
  for (const layout of VISUAL_LAYOUTS) {
    for (const slug of FIRST_RUN_SLUGS) {
      out.push(shot("first-run", layout, PREFERRED_MODE[layout], pageOf(slug)));
    }
  }
  for (const layout of VISUAL_LAYOUTS) {
    out.push(shot("narrow", layout, PREFERRED_MODE[layout], pageOf("home")));
  }
  return out;
}
