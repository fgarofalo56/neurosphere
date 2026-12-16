/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this file and
 * adds the states to `KpiCard`. A KPI tile shows a value, a skeleton while loading, "No data yet"
 * with a link to the next step, or "Could not load" with Retry. Never the word "unknown".
 */
export const KPI_TILE_STATES = ["value", "loading", "no-data", "error"] as const;
export type KpiTileState = (typeof KPI_TILE_STATES)[number];
