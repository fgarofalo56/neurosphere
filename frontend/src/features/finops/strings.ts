export const STRINGS = {
  pageTitle: "Cost forecast",
  pageSummary:
    "A trend projection of spend with an uncertainty band, with estimated and invoiced cost kept apart.",
  helpLabel: "About this forecast",
  domainRequiredNext: "Open the overview",
  kpiNoDataNext: "Connect a data source",
  setPricesNext: "Set prices in Admin Pricing",
  noReasonGiven: "no reason given",
  toolbarLabel: "Forecast controls",
  history: "History (days)",
  horizon: "Horizon (days)",
  currency: "Currency",
  domainRequiredTitle: "Select a domain",
  domainRequired: "Pick a domain to see its cost forecast.",
  loading: "Loading forecast",
  failedTitle: "Could not load the forecast",
  failedBody: "The service did not return the forecast. Try again.",
  noForecastTitle: "No forecast for this request",
  unavailableReasonPrefix: "Reason:",
  noCostHistoryHint:
    "No cost has been recorded for this domain in this window, so there is nothing to project from. Connect a cost source, or wait for the first recorded cost.",
  priceVersionUnresolvedHint:
    "No price version covers this window. An operator must load a price sheet that prices this domain's models.",
  genericUnavailableHint:
    "The service cannot produce a forecast for this request. An operator can check the reason code above; retrying will not change the answer.",
  workspace: "Cost forecast",
  unknown: "unknown",
  incomplete: "incomplete",
  complete: "complete",
  estimated: "Estimated",
  invoiced: "Invoiced",
  neverSummed:
    "Estimated and invoiced cost are different bases. They are charted and totalled separately and never added together.",
  noForecastPrefix: "no forecast",
  historyTotal: "History total",
  horizonActual: "Horizon actual",
  horizonForecast: "Horizon forecast",
  bandNote:
    "The band is the pair of dashed lower and upper bound lines, also listed as lower and upper columns in the table view.",
  noClaim: "This forecast is a projection only and makes no claim about cost reduction.",
  methodTitle: "Method",
  method: "Method",
  confidence: "Confidence",
  fitPoints: "Fit points",
  excludedDays: "Excluded incomplete days",
  asOf: "First forecast day",
  priceVersions: "Price versions",
  primaryPriceVersion: "Price version",
  tableTitle: "Table view",
  columns: {
    day: "Day",
    phase: "Phase",
    actual: "Actual",
    forecast: "Forecast",
    lower: "Lower bound",
    upper: "Upper bound",
    inBand: "Within band",
  },
  yes: "yes",
  no: "no",
  none: "none",
} as const;

export const HISTORY_OPTIONS = [7, 14, 30, 60, 90] as const;
export const HORIZON_OPTIONS = [1, 7, 14, 21, 31] as const;
export const CURRENCY_OPTIONS = ["USD", "EUR", "GBP", "CAD"] as const;
export const DEFAULT_HISTORY = 30;
export const DEFAULT_HORIZON = 14;
export const DEFAULT_CURRENCY = "USD";
