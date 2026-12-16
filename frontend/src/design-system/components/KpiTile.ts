/**
 * PRP-142 item 2. A KPI tile (the `KpiCard` component) shows a value, a skeleton while loading,
 * "No data yet" with a link to the next step, or "Could not load" with Retry. Never the word
 * "unknown", and never 0 standing in for missing data.
 */
export const KPI_TILE_STATES = ["value", "loading", "no-data", "error"] as const;
export type KpiTileState = (typeof KPI_TILE_STATES)[number];

/** The next step shown under "No data yet". */
export interface KpiTileNext {
  readonly label: string;
  /** Route to open, for example "/admin/sources/connectors". */
  readonly to: string;
}

/**
 * True when `value` is not a real figure: nothing, an empty string, a boolean, or the legacy
 * placeholder word "unknown" that older callers pass. The number 0 is a real figure.
 */
export function isMissingKpiValue(value: unknown): boolean {
  if (value === undefined || value === null || typeof value === "boolean") return true;
  if (typeof value === "string") {
    const text = value.trim().toLowerCase();
    return text === "" || text === "unknown";
  }
  return false;
}

/** The state a tile renders: an explicit non-value state wins; a missing value is "no-data". */
export function resolveKpiState(state: KpiTileState | undefined, value: unknown): KpiTileState {
  if (state !== undefined && state !== "value") return state;
  return isMissingKpiValue(value) ? "no-data" : "value";
}
