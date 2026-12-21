import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-134 item 6: product metrics mock (SYNTHETIC numbers only). Imitates
 * services/api/neurosphere_api/metrics/product/router.py:
 *
 * - `GET /api/v1/metrics/product/domains/{d}` answers the acceptance and completeness blocks;
 * - `GET /api/v1/metrics/product/customer` answers the weekly-active-users and answer-time blocks
 *   for the admin persona only (every other persona is 403, like the real customer-level check).
 *
 * Every block carries `data_origin: "synthetic"`. People are never named.
 */

const DOMAIN_PATH = /^\/api\/v1\/metrics\/product\/domains\/([^/]+)$/;
const CUSTOMER_PATH = "/api/v1/metrics/product/customer";

const TARGETS = {
  acceptance: "Target (original PRD): more than 60 percent",
  completeness: "Target (original PRD): more than 95 percent",
  wau: "Target (original PRD): more than 40 percent",
  answer: "Target (original PRD): 80 percent less time than manual search",
} as const;

function week(
  label: string,
  start: string,
  end: string,
  extra: Record<string, unknown>,
): Record<string, unknown> {
  return {
    week: label,
    window_start: `${start}T00:00:00.000000Z`,
    window_end: `${end}T00:00:00.000000Z`,
    active_users: null,
    sample_count: null,
    median_ms: null,
    p95_ms: null,
    outcomes: null,
    suppressed: false,
    ...extra,
  };
}

function block(over: Record<string, unknown>): Record<string, unknown> {
  return {
    reason: null,
    numerator: null,
    denominator: null,
    value: null,
    window_start: null,
    window_end: null,
    data_origin: "synthetic",
    weeks: [],
    parts: [],
    partial: false,
    comparison: null,
    ...over,
  };
}

function part(label: string, numerator: number): Record<string, unknown> {
  return { label, status: "measured", numerator, denominator: 12, reason: null, basis: null };
}

function domainBlocks(): Record<string, unknown>[] {
  return [
    block({
      key: "recommendation_acceptance",
      label: "Recommendation acceptance rate",
      status: "measured",
      numerator: 18,
      denominator: 30,
      value: 0.6,
      window_start: "2026-11-21T09:00:00Z",
      window_end: "2026-12-21T09:00:00Z",
      source: "recommendations.match_metrics",
      basis:
        "Accepted recommendations divided by accepted plus rejected ones in this domain and window, as the agent matcher counts them.",
      target: TARGETS.acceptance,
    }),
    block({
      key: "agent_metadata_completeness",
      label: "Agent metadata completeness",
      status: "measured",
      numerator: 9,
      denominator: 12,
      value: 0.75,
      source: "catalog.completeness",
      basis:
        "Active agents in the domains you can read that carry an owner, a version label and capability tags, divided by all such agents scanned.",
      target: TARGETS.completeness,
      parts: [part("Owner", 11), part("Version label", 10), part("Capability tags", 9)],
    }),
  ];
}

function customerBlocks(): Record<string, unknown>[] {
  return [
    block({
      key: "copilot_weekly_active_users",
      label: "Copilot weekly active users",
      status: "measured",
      numerator: 14,
      denominator: 40,
      value: 0.35,
      window_start: "2026-12-14T00:00:00Z",
      window_end: "2026-12-21T00:00:00Z",
      source: "product_usage",
      basis:
        "Distinct people who started at least one copilot turn in the last complete ISO week, divided by the principals with a role in the customer's policy store, counted when you read this page (as at read time).",
      target: TARGETS.wau,
      weeks: [
        week("2026-W50", "2026-12-14", "2026-12-21", { active_users: 14 }),
        week("2026-W49", "2026-12-07", "2026-12-14", { active_users: 11 }),
        week("2026-W48", "2026-11-30", "2026-12-07", { suppressed: true }),
      ],
    }),
    block({
      key: "copilot_answer_time",
      label: "Copilot answer time",
      status: "measured",
      window_start: "2026-12-14T00:00:00Z",
      window_end: "2026-12-21T00:00:00Z",
      source: "product_usage",
      basis:
        "Time from the copilot accepting a question to its final event, per complete ISO week, as median and 95th percentile.",
      target: TARGETS.answer,
      weeks: [
        week("2026-W50", "2026-12-14", "2026-12-21", {
          sample_count: 120,
          median_ms: 3200,
          p95_ms: 9100,
          outcomes: { done: 101, abstain: 12, other: 7 },
        }),
        week("2026-W49", "2026-12-07", "2026-12-14", { suppressed: true }),
      ],
      comparison: {
        status: "not_measurable",
        reason: "no_baseline",
        text: "The original PRD target compares the copilot with manual search. No manual-search time was ever measured, so the comparison is not measured here.",
      },
    }),
  ];
}

function json(ctx: FeatureMockContext, body: unknown): void {
  ctx.res.writeHead(200, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined || ctx.req.method !== "GET") return false;
  const domainMatch = DOMAIN_PATH.exec(url.pathname);
  if (domainMatch === null && url.pathname !== CUSTOMER_PATH) return false;
  if (!ctx.authorized) {
    ctx.res.writeHead(401, { "content-type": "application/problem+json", ...ctx.cors });
    ctx.res.end(JSON.stringify({ error: "missing or unrecognised token" }));
    return true;
  }
  if (domainMatch !== null) {
    const domain = decodeURIComponent(domainMatch[1] ?? "");
    if (!ctx.readableDomains.includes(domain)) {
      ctx.forbidden();
      return true;
    }
    json(ctx, {
      domain_id: domain,
      generated_at: "2026-12-21T09:00:00.000000Z",
      blocks: domainBlocks(),
    });
    return true;
  }
  if (ctx.role !== "admin") {
    ctx.forbidden();
    return true;
  }
  json(ctx, {
    generated_at: "2026-12-21T09:00:00.000000Z",
    min_group: 3,
    blocks: customerBlocks(),
  });
  return true;
};
