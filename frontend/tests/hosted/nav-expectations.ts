import { readFileSync } from "node:fs";

/**
 * PRP-82 item 3: what the signed-in navigation walk expects of each route. The data lives in
 * `nav-expectations.json` so the offline test (tests/unit/hosted_profile/test_nav_expectations.py)
 * can parse it without a TypeScript toolchain; this module only types and loads it.
 */

export type SourceKey = "foundry" | "apim_gateway" | "billing" | "azure_monitor_telemetry";

/** An empty or not-configured page that is acceptable, with a reason and the PRP that owns it. */
export interface Allowed {
  readonly reason: string;
  readonly owner: string;
  /** The page may show a "not configured" or "not available in this deployment" message. */
  readonly not_configured?: boolean;
  /**
   * The page may show no row and no empty marker at all (a rows test id that never renders).
   * Honoured only when none of the entry's sources is `connected` or `failing`; recorded in
   * `allowed_reason`.
   */
  readonly no_rows_reason?: string;
}

/** An API answer (4xx only) the page may cause. A 5xx fails the walk whatever is listed here. */
export interface AllowedAnswer {
  readonly status: number;
  readonly path_prefix: string;
  readonly reason: string;
  readonly owner: string;
}

export interface Via {
  /** The list route that links to the detail route. */
  readonly list: string;
  /** Selector of the first-hop link on the list page. */
  readonly link: string;
  /** Selector of a second-hop link on the first-hop page (two-hop routes). */
  readonly then?: string;
}

export interface NavExpectation {
  /** `data-testid` of a data row; a page that shows none must show an allowed empty state. */
  readonly rows?: string;
  /** `data-testid` of the page's own empty state (the shared `empty-state` slot is always checked). */
  readonly empty?: string;
  /** `data-testid` a page with no rows must render, so a heading alone does not pass it. */
  readonly content?: string;
  /** Sources (PRP-139 source status) the page reads. */
  readonly sources?: readonly SourceKey[];
  readonly via?: Via;
  readonly allowed?: Allowed;
  readonly answers?: readonly AllowedAnswer[];
}

export interface NavExpectations {
  readonly routes: Readonly<Record<string, NavExpectation>>;
}

export function loadNavExpectations(): NavExpectations {
  const raw = readFileSync(new URL("./nav-expectations.json", import.meta.url), "utf8");
  return JSON.parse(raw) as NavExpectations;
}

export const NAV_EXPECTATIONS: NavExpectations = loadNavExpectations();
