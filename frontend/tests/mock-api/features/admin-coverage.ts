import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-117 item 6 mock: the read-only estate coverage route (services/api/openapi.json).
 *
 * `GET /api/v1/admin/sources/coverage` answers `{items, truncated}`. The sample rows cover every
 * state, including a null coverage and a null lag (unknown is null, never 0). The admin persona
 * only (customer-level `config.manage`); any other persona gets 403 `customer_scope_required`.
 * Any other method is 405: there is no write route. Every value is SYNTHETIC.
 */

export const COVERAGE_API = "/api/v1/admin/sources/coverage";

const BASE = {
  not_built_reason: null,
  coverage_expected: null,
  coverage_answered: null,
  freshness_lag_ms: null,
  last_run_at: null,
  last_success_at: null,
  verification_file: null,
  reason: null,
  config_id: null,
};

export const COVERAGE_ITEMS: readonly Record<string, unknown>[] = [
  {
    ...BASE,
    connector_kind: "entra-identity",
    display_name: "Entra identity",
    config_id: "cfg-entra",
    state: "healthy",
    coverage_expected: 40,
    coverage_answered: 40,
    freshness_lag_ms: 120000,
    last_run_at: "2026-12-14T09:00:00Z",
    last_success_at: "2026-12-14T09:00:00Z",
    verification_file: "docs/connectors/verification/otel-genai-tool-service.md",
  },
  {
    ...BASE,
    connector_kind: "github-copilot",
    display_name: "GitHub Copilot",
    config_id: "cfg-gh",
    state: "degraded",
    reason: "events_rejected",
    coverage_expected: 10,
    coverage_answered: 7,
    freshness_lag_ms: 600000,
    last_run_at: "2026-12-14T08:50:00Z",
    last_success_at: "2026-12-14T08:20:00Z",
  },
  {
    ...BASE,
    connector_kind: "openai-enterprise",
    display_name: "OpenAI Enterprise",
    config_id: "cfg-openai",
    state: "rate_limited",
    reason: "rate_limited",
    coverage_expected: 5,
    coverage_answered: 2,
    freshness_lag_ms: 3600000,
    last_run_at: "2026-12-14T08:00:00Z",
    last_success_at: "2026-12-14T07:00:00Z",
  },
  {
    ...BASE,
    connector_kind: "purview",
    display_name: "Purview",
    config_id: "cfg-purview",
    state: "failing",
    reason: "connector_unreachable",
    last_run_at: "2026-12-14T08:55:00Z",
  },
  {
    ...BASE,
    connector_kind: "unity-catalog",
    display_name: "Unity Catalog",
    state: "not_built",
    not_built_reason: "Not built yet: waiting for the vendor export API.",
  },
  {
    ...BASE,
    connector_kind: "m365-copilot",
    display_name: "Microsoft 365 Copilot",
    config_id: "cfg-m365",
    state: "idle",
    coverage_expected: 0,
    coverage_answered: 0,
    freshness_lag_ms: 0,
    last_run_at: "2026-12-14T09:00:00Z",
    last_success_at: "2026-12-14T09:00:00Z",
  },
  {
    ...BASE,
    connector_kind: "cursor",
    display_name: "Cursor",
    state: "not_configured",
  },
  {
    ...BASE,
    connector_kind: "anthropic-claude",
    display_name: "Anthropic Claude",
    config_id: "cfg-claude",
    state: "awaiting_first_run",
  },
  {
    ...BASE,
    connector_kind: "github-issues",
    display_name: "GitHub Issues",
    config_id: "cfg-issues",
    state: "disabled",
  },
  {
    ...BASE,
    connector_kind: "entra-shadow-ai",
    display_name: "Entra shadow AI",
    config_id: "cfg-shadow",
    state: "stale",
    reason: "connector_runner_not_reporting",
    last_run_at: "2026-12-10T09:00:00Z",
    last_success_at: "2026-12-10T09:00:00Z",
  },
];

function reply(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  if (url.pathname !== COVERAGE_API) return false;
  if (ctx.req.method !== "GET") {
    ctx.problem(405, "method_not_allowed", undefined, "this route is read-only");
    return true;
  }
  if (!ctx.authorized) {
    reply(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  if (ctx.role !== "admin") {
    ctx.problem(
      403,
      "forbidden",
      "customer_scope_required",
      "every domain needs customer-level config.manage; name a domain_id",
    );
    return true;
  }
  reply(ctx, 200, { items: COVERAGE_ITEMS, truncated: false });
  return true;
};
