import type { FeatureMockHandler } from "./context.ts";

/**
 * PRP-31 item 6 mock: `GET /api/v1/finops/domains/{d}/forecast`. Synthetic numbers only.
 * USD answers a full forecast with one unknown and one incomplete day; EUR answers "forecast
 * unavailable" for both series; GBP answers 200 with `available: false` and reason
 * `price_version_unresolved`; any other currency
 * answers a plain forecast.
 */
const FORECAST_PATH = /^\/api\/v1\/finops\/domains\/([^/]+)\/forecast$/;
const AS_OF = Date.UTC(2026, 9, 15);
const DAY_MS = 86_400_000;

type Amt = {
  value: string | null;
  status: "known" | "unknown";
  complete: boolean;
  reason: string | null;
};

const known = (n: number, complete = true): Amt => ({
  value: n.toFixed(2),
  status: "known",
  complete,
  reason: complete ? null : "partial_day",
});
const unknown = (reason: string): Amt => ({
  value: null,
  status: "unknown",
  complete: false,
  reason,
});
const isoDay = (offset: number): string =>
  new Date(AS_OF + offset * DAY_MS).toISOString().slice(0, 10);

function series(
  kind: "estimated" | "invoiced",
  currency: string,
  historyDays: number,
  horizonDays: number,
  available: boolean,
  unavailableReason = "insufficient_complete_history",
) {
  const base = kind === "estimated" ? 120 : 100;
  const points: unknown[] = [];
  for (let i = -historyDays; i < 0; i++) {
    let actual = known(base + (i + historyDays) * 1.5 + ((i * 7) % 5));
    if (i === -3) actual = unknown(kind === "estimated" ? "metering_gap" : "invoice_not_posted");
    if (i === -5) actual = known(base * 0.4, false);
    points.push({ day: isoDay(i), phase: "history", actual, forecast: null, within_band: null });
  }
  for (let i = 0; i < horizonDays; i++) {
    const value = base + (historyDays + i) * 1.5;
    points.push({
      day: isoDay(i),
      phase: "horizon",
      actual: unknown("not_yet_billed"),
      forecast: available
        ? {
            value: value.toFixed(2),
            lower: (value - 10 - i).toFixed(2),
            upper: (value + 10 + i).toFixed(2),
          }
        : null,
      within_band: null,
    });
  }
  const sum = (from: number, to: number) => {
    let total = 0;
    for (let i = from; i < to; i++) total += base + (i + historyDays) * 1.5;
    return total;
  };
  return {
    kind,
    currency,
    points,
    summary: {
      history_actual: known(sum(-historyDays, 0) - 90, false),
      horizon_actual: unknown("not_yet_billed"),
      horizon_forecast: available
        ? {
            value: sum(0, horizonDays).toFixed(2),
            lower: (sum(0, horizonDays) - 12 * horizonDays).toFixed(2),
            upper: (sum(0, horizonDays) + 12 * horizonDays).toFixed(2),
          }
        : null,
    },
    forecast_available: available,
    forecast_unavailable_reason: available ? null : unavailableReason,
    fit_points: available ? historyDays - 2 : 0,
    excluded_incomplete_days: 2,
    residual_std: available ? "3.20" : null,
  };
}

/** PRP-115: synthetic budget status, one budget past its cut-off and one with no ledger tags. */
const BUDGETS_PATH = "/api/v1/finops/budgets";
const PROPOSAL_PATH = /^\/api\/v1\/finops\/budgets\/[^/]+\/cutoff-proposal$/;

function budgetStatus(id: string, domain: string, over: Record<string, unknown>) {
  return {
    budget_id: id,
    domain_id: domain,
    period: "monthly",
    currency: "USD",
    limit: "1000",
    state: "ok",
    reason: null,
    spent: "1100.00",
    lower_bound: false,
    percent: "110.00",
    coverage: 1,
    crossed: [50, 80, 100],
    thresholds: [50, 80, 100],
    cutoff_threshold: 100,
    cutoff_crossed: true,
    projected: "1500.00",
    projection_label: "run-rate projection",
    projection_days_of_data: 10,
    projected_exceeds_limit: true,
    can_propose: true,
    gateway_advisory_only: false,
    cloud: "commercial",
    ...over,
  };
}

function handleBudgets(ctx: Parameters<FeatureMockHandler>[0], url: URL): boolean {
  if (ctx.req.method === "GET" && url.pathname === BUDGETS_PATH) {
    const items = ctx.readableDomains.flatMap((d, i) => [
      budgetStatus(`synthetic-${i}-monthly`, d, {}),
      budgetStatus(`synthetic-${i}-tagged`, d, {
        state: "not_evaluable",
        reason: "ledger_has_no_tags",
        spent: null,
        percent: null,
        crossed: [],
        cutoff_crossed: false,
        projected: null,
        projection_label: null,
        projection_days_of_data: null,
        projected_exceeds_limit: false,
        can_propose: false,
      }),
    ]);
    ctx.res.writeHead(200, { "content-type": "application/json", ...ctx.cors });
    ctx.res.end(JSON.stringify({ items, next_cursor: null, truncated: false }));
    return true;
  }
  if (ctx.req.method === "POST" && PROPOSAL_PATH.test(url.pathname)) {
    ctx.res.writeHead(201, { "content-type": "application/json", ...ctx.cors });
    ctx.res.end(JSON.stringify({ intent: { intent_id: "synthetic-intent-1", state: "drafted" } }));
    return true;
  }
  return false;
}

export const handle: FeatureMockHandler = (ctx) => {
  // Registry tests pass an empty context to prove placeholders stay inert; stay inert too.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  if (handleBudgets(ctx, url)) return true;
  const m = FORECAST_PATH.exec(url.pathname);
  if (m === null || ctx.req.method !== "GET") return false;
  const domain = decodeURIComponent(m[1] ?? "");
  if (!ctx.readableDomains.includes(domain)) {
    ctx.forbidden();
    return true;
  }
  const history = Number(url.searchParams.get("history_days") ?? "30");
  const horizon = Number(url.searchParams.get("horizon_days") ?? "14");
  const currency = url.searchParams.get("currency") ?? "USD";
  if (
    !Number.isInteger(history) ||
    history < 7 ||
    history > 90 ||
    !Number.isInteger(horizon) ||
    horizon < 1 ||
    horizon > 31 ||
    !/^[A-Z]{3}$/.test(currency)
  ) {
    ctx.problem(
      422,
      "invalid_request",
      undefined,
      "history_days 7-90, horizon_days 1-31, currency ISO 4217",
    );
    return true;
  }
  // GBP: no price version covers the window. The real API answers 200 with `available: false`
  // (issue 560), no price version and no forecast value in either series.
  const unpriced = currency === "GBP";
  const available = currency !== "EUR" && !unpriced;
  const seriesReason = unpriced ? "price_version_unresolved" : undefined;
  const body = {
    domain_id: domain,
    as_of: isoDay(0),
    method: {
      name: "linear_trend_ols",
      description: "Ordinary least squares trend over complete history days.",
      confidence_level: "0.95",
      z: "1.96",
      min_fit_points: 7,
      history_days: history,
      horizon_days: horizon,
      savings_claim: false,
    },
    available: !unpriced,
    unavailable_reason: unpriced ? "price_version_unresolved" : null,
    price_version_id: unpriced ? null : "synthetic-prices-2026-10",
    price_version_ids: unpriced ? [] : ["synthetic-prices-2026-10", "synthetic-prices-2026-09"],
    estimated: series("estimated", currency, history, horizon, available, seriesReason),
    invoiced: series("invoiced", currency, history, horizon, available, seriesReason),
  };
  ctx.res.writeHead(200, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
  return true;
};
