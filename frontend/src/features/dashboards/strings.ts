/** Every status string for dashboards lives here so tests assert exact values. No vendor names. */
import type { AnalyticsState, PriceVersion } from "./types";

export const STRINGS = {
  unknown: "unknown",
  estimated: "estimated",
  invoiced: "invoiced",
  incompleteTotal: "incomplete total (partial sum of known parts)",
  incompleteData: "incomplete data",
  truncated: "truncated series",
  priceVersionUnknown: "price version: unknown",
  watermarkLabel: "Data watermark",
  lagLabel: "Lag",
  billingFreshnessLabel: "Billing source freshness",
  analyticsState: {
    available: "analytics: available",
    delayed: "analytics: delayed",
    disabled: "analytics: disabled",
  } satisfies Record<AnalyticsState, string>,
  noReason: "no reason given",
  undeterminedCurrency: "currency undetermined",
  freshnessTitle: "Data freshness",
  analyticsTitle: "Analytics",
  totalLabel: "Total",
  incompleteDelta: "incomplete total",
  domainRequiredTitle: "Choose a domain",
  domainRequired: "Choose a domain to view this dashboard.",
  domainRequiredNext: "Open the overview",
  kpiNoDataNext: "Connect a data source",
  kpiLoadingLabel: "Loading",
  summaries: {
    cost: "Estimated and invoiced spend for the selected domain, kept apart and never added together.",
    latency: "How quickly the selected domain's models answer, and how often calls fail.",
    coverage: "How much of the selected domain's activity is reported by connected sources.",
  },
  helpLabel: "About these figures",
  help: [
    "A figure that the sources did not report shows as No data yet. It is never shown as 0.",
    "Totals are partial sums of the known parts and are marked incomplete when a part is missing.",
    "Estimated and invoiced figures are different bases and are never combined.",
  ],
  emptyTitle: "No data in this window",
  emptyBody: "The API returned no series for this window. This is not a zero.",
  chartEmpty: "No points to chart in this window.",
  loadingLabel: "Loading",
  errorBody: "The request failed. This is not an empty result. Try again later.",
  tableColumns: { time: "Time", value: "Value", basis: "Basis", price: "Price version" },
} as const;

export function priceVersionText(pv: PriceVersion): string {
  return `price version ${pv.id} (effective ${pv.effective_date})`;
}

export function lagText(seconds: number): string {
  return `${seconds} s`;
}
