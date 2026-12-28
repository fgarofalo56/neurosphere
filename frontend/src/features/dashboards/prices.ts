import type { MetricValue, Series } from "./types";

/** Pure data-honesty rules about prices, shared by the cost page and the home cards. */

export function usesSyntheticPrices(m: MetricValue): boolean {
  return m.synthetic_prices === true || m.price_version?.synthetic === true;
}

export function seriesUsesSyntheticPrices(s: Series): boolean {
  return usesSyntheticPrices(s.total) || s.points.some((p) => usesSyntheticPrices(p.value));
}

/**
 * The bucket of calls that have no price: an amount series with no currency and no known total.
 * It is not a currency and not missing data, so it gets a sentence instead of a card or a chart.
 */
export function isUnpriced(s: Series): boolean {
  return s.unit === "currency" && s.currency === null && s.total.status !== "known";
}

/** The newest bucket that has a value. Percentiles are never averaged or added. */
export function latestKnownPoint(s: Series): { readonly t: string; readonly value: number } | null {
  let latest: { t: string; value: number } | null = null;
  for (const p of s.points) {
    if (p.value.status !== "known" || p.value.value === null) continue;
    if (latest === null || p.t > latest.t) latest = { t: p.t, value: p.value.value };
  }
  return latest;
}
