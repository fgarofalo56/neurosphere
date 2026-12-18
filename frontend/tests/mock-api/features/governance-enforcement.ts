import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";
import { GOVPOLICY_DOMAIN, MANAGE_ROLES, PROPOSE_ROLES } from "./governance-policy.ts";

/**
 * PRP-112 item 6 mock: `/api/v1/governance/enforcement/gateway/**` shaped after
 * `services/api/neurosphere_api/governance/enforcement/gateway/{models,router}.py`. Every id is
 * SYNTHETIC. Stateless: a record answers `applied`, a check of `ENF_BINDING_DRIFTED_ID` answers
 * drifted, so parallel browser workers never see each other's writes.
 *
 * ERROR-PATH TRIGGERS (code / reason as the real server sends them)
 * - 401: no recognised token. 403 `forbidden`: any domain but `GOVPOLICY_DOMAIN`; a read by the
 *   investigator persona; apply/remove by a role without `action.propose`; record/check by a role
 *   without `govpolicy.manage`.
 * - 404 `not_found`: any other binding id.
 * - 409 `gateway_observe_mode`: apply on `ENF_BINDING_OBSERVE_ID`; `binding_not_enforce`: apply
 *   on `ENF_BINDING_AUDIT_ID`.
 */

export const ENF_API = "/api/v1/governance/enforcement/gateway";
export const ENF_DOMAIN = GOVPOLICY_DOMAIN;
export const ENF_BINDING_ENFORCE_ID = `b-${"a".repeat(32)}`;
export const ENF_BINDING_AUDIT_ID = `b-${"b".repeat(32)}`;
export const ENF_BINDING_OBSERVE_ID = `b-${"c".repeat(32)}`;
export const ENF_BINDING_DRIFTED_ID = `b-${"d".repeat(32)}`;
export const ENF_GATEWAY_ID = `gw-${"e".repeat(32)}`;
export const ENF_GATEWAY_OBSERVE_ID = `gw-${"f".repeat(32)}`;
export const ENF_INTENT_ID = "00000000-0000-4000-8000-0000000e0f01";

const STAMP = "2026-11-10T09:00:00Z";
const NOTE =
  "Gateway enforcement is verified on the in-memory gateway twin only; the live gateway check (G17) is open.";
const CAPABILITY = {
  point: "gateway",
  can_block: true,
  what_it_blocks:
    "Only model traffic through a NeuroSphere-managed APIM gateway in manage mode on NeuroSphere-owned products; Commercial only.",
  owning_prp: "PRP-112",
};

interface Fixture {
  readonly id: string;
  readonly policy: string;
  readonly mode: "audit" | "enforce";
  readonly gateway: string;
  readonly gatewayMode: "observe" | "manage";
  readonly state: string;
}

const FIXTURES: readonly Fixture[] = [
  {
    id: ENF_BINDING_ENFORCE_ID,
    policy: "fin-models",
    mode: "enforce",
    gateway: ENF_GATEWAY_ID,
    gatewayMode: "manage",
    state: "pending",
  },
  {
    id: ENF_BINDING_DRIFTED_ID,
    policy: "fin-models-eu",
    mode: "enforce",
    gateway: ENF_GATEWAY_ID,
    gatewayMode: "manage",
    state: "applied",
  },
  {
    id: ENF_BINDING_AUDIT_ID,
    policy: "fin-audit",
    mode: "audit",
    gateway: ENF_GATEWAY_ID,
    gatewayMode: "manage",
    state: "pending",
  },
  {
    id: ENF_BINDING_OBSERVE_ID,
    policy: "fin-observe",
    mode: "enforce",
    gateway: ENF_GATEWAY_OBSERVE_ID,
    gatewayMode: "observe",
    state: "pending",
  },
];

function view(f: Fixture, state = f.state): Record<string, unknown> {
  const observe = f.gatewayMode === "observe";
  return {
    binding: {
      schema_version: "1.0.0",
      binding_id: f.id,
      cloud: "commercial",
      customer_id: "e2e",
      domain_id: ENF_DOMAIN,
      policy_id: f.policy,
      policy_version: 1,
      point: "gateway",
      mode: f.mode,
      state,
      target: {
        canonical_id: `commercial:e2e:apim:gateway:${f.gateway}`,
        entity_type: "gateway",
      },
      last_verified_at: state === "applied" ? STAMP : null,
    },
    etag: `"etag-${f.id.slice(2, 8)}"`,
    version: 1,
    retired: false,
    capability: CAPABILITY,
    gateway_id: f.gateway,
    gateways: [],
    advisory: observe ? "gateway in observe mode" : null,
    note: NOTE,
  };
}

function json(ctx: FeatureMockContext, status: number, body: unknown, type = "application/json") {
  ctx.res.writeHead(status, { "content-type": type, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function problem(ctx: FeatureMockContext, status: number, code: string, reason: string): void {
  json(
    ctx,
    status,
    {
      schema_version: "1.0.0",
      type: `https://neurosphere.invalid/problems/${code.replaceAll("_", "-")}`,
      title: reason,
      status,
      detail: reason,
      instance: ctx.url.pathname,
      code,
      reason,
      retryable: false,
      correlation_id: ctx.correlationId,
    },
    "application/problem+json",
  );
}

function actionView(f: Fixture, kind: "apply" | "remove"): Record<string, unknown> {
  return {
    intent: {
      intent_id: ENF_INTENT_ID,
      action_kind: "gateway_policy_apply",
      state: "validated",
      domain_id: ENF_DOMAIN,
      target: { canonical_id: f.id, entity_type: "enforcement_binding" },
      parameters: { operation: kind, gateway_id: f.gateway },
    },
    advisory: false,
    requires_approval: true,
    self_approval_forbidden: true,
    review_item_id: null,
    execution: null,
  };
}

const ROUTE =
  /^\/api\/v1\/governance\/enforcement\/gateway\/domains\/([^/]+)\/bindings(?:\/([^/]+))?(?:\/(apply|remove|record|check))?$/;

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const requestUrl = (ctx as { url?: URL }).url;
  if (requestUrl !== undefined && handleToolGuard(ctx, requestUrl)) return true;
  if (requestUrl === undefined || !requestUrl.pathname.startsWith(ENF_API)) return false;
  const match = ROUTE.exec(requestUrl.pathname);
  if (match === null) {
    problem(ctx, 404, "not_found", "route_not_found");
    return true;
  }
  if (!ctx.authorized) {
    json(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const domain = decodeURIComponent(match[1] ?? "");
  const bindingId = match[2];
  const verb = match[3];
  if (domain !== ENF_DOMAIN || ctx.role === "investigator") {
    problem(ctx, 403, "forbidden", "forbidden");
    return true;
  }
  if (bindingId === undefined) {
    if (ctx.req.method !== "GET") {
      json(ctx, 405, { error: "method not allowed" });
      return true;
    }
    json(ctx, 200, { items: FIXTURES.map((f) => view(f)) });
    return true;
  }
  const fixture = FIXTURES.find((f) => f.id === bindingId);
  if (fixture === undefined) {
    problem(ctx, 404, "not_found", "binding_not_found");
    return true;
  }
  if (verb === undefined) {
    json(ctx, 200, view(fixture));
    return true;
  }
  if (ctx.req.method !== "POST") {
    json(ctx, 405, { error: "method not allowed" });
    return true;
  }
  const role = ctx.role ?? "";
  if (verb === "apply" || verb === "remove") {
    if (!PROPOSE_ROLES.includes(role)) {
      problem(ctx, 403, "forbidden", "forbidden");
      return true;
    }
    if (fixture.gatewayMode === "observe") {
      problem(ctx, 409, "conflict", "gateway_observe_mode");
      return true;
    }
    if (verb === "apply" && fixture.mode !== "enforce") {
      problem(ctx, 409, "conflict", "binding_not_enforce");
      return true;
    }
    json(ctx, 201, actionView(fixture, verb));
    return true;
  }
  if (!MANAGE_ROLES.includes(role)) {
    problem(ctx, 403, "forbidden", "forbidden");
    return true;
  }
  if (verb === "record") {
    json(ctx, 200, view(fixture, "applied"));
    return true;
  }
  const drifted = fixture.id === ENF_BINDING_DRIFTED_ID;
  json(ctx, 200, {
    binding: view(fixture, drifted ? "drifted" : fixture.state),
    drifted,
    reason: drifted ? "governance_fragment_missing" : null,
  });
  return true;
};

/**
 * PRP-113 item 6 mock: `/api/v1/governance/enforcement/tools/domains/{d}/{bindings,
 * decisions/summary}` shaped after `services/api/neurosphere_api/governance/enforcement/tools/
 * models.py`. Read only and stateless; every id is SYNTHETIC. 401 without a token; 403 for any
 * domain but `GOVPOLICY_DOMAIN` and for the investigator persona.
 */
export const TOOL_GUARD_API = "/api/v1/governance/enforcement/tools";
const TOOL_STATEMENT = "blocks NeuroSphere's own tool calls only";
const TOOL_ROUTE =
  /^\/api\/v1\/governance\/enforcement\/tools\/domains\/([^/]+)\/(bindings|decisions\/summary)$/;
const TOOL_POINTS = [
  { point: "tool_call", id: "1", blocks: "NeuroSphere's own copilot tool calls." },
  { point: "mcp_server", id: "2", blocks: "Calls to NeuroSphere's MCP server tools." },
  {
    point: "mcp_client",
    id: "3",
    blocks: "NeuroSphere's outbound calls to registered external MCP servers.",
  },
] as const;

function toolRow(p: (typeof TOOL_POINTS)[number]): Record<string, unknown> {
  return {
    binding: {
      schema_version: "1.0.0",
      binding_id: `b-${p.id.repeat(32)}`,
      cloud: "commercial",
      customer_id: "e2e",
      domain_id: ENF_DOMAIN,
      policy_id: "fin-pii",
      policy_version: 1,
      point: p.point,
      mode: p.point === "tool_call" ? "enforce" : "audit",
      state: "pending",
      target: null,
      last_verified_at: null,
    },
    etag: `"etag-tool-${p.id}"`,
    version: 1,
    retired: false,
    capability: {
      point: p.point,
      can_block: true,
      what_it_blocks: p.blocks,
      owning_prp: "PRP-113",
    },
    statement: TOOL_STATEMENT,
    last_24h: {
      allow: 3,
      audit: p.point === "tool_call" ? 0 : 1,
      deny: p.point === "tool_call" ? 2 : 0,
    },
  };
}

function handleToolGuard(ctx: FeatureMockContext, url: URL): boolean {
  if (!url.pathname.startsWith(TOOL_GUARD_API)) return false;
  const match = TOOL_ROUTE.exec(url.pathname);
  if (match === null) {
    problem(ctx, 404, "not_found", "route_not_found");
    return true;
  }
  if (!ctx.authorized) {
    json(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  if (decodeURIComponent(match[1] ?? "") !== ENF_DOMAIN || ctx.role === "investigator") {
    problem(ctx, 403, "forbidden", "forbidden");
    return true;
  }
  if (ctx.req.method !== "GET") {
    json(ctx, 405, { error: "method not allowed" });
    return true;
  }
  if (match[2] === "bindings") {
    json(ctx, 200, {
      guard_state: "active",
      statement: TOOL_STATEMENT,
      items: TOOL_POINTS.map(toolRow),
    });
    return true;
  }
  json(ctx, 200, {
    domain_id: ENF_DOMAIN,
    since: "2026-11-09T09:00:00Z",
    until: STAMP,
    window_hours: 24,
    guard_state: "active",
    source: "process",
    items: [{ point: "tool_call", tool: "search_catalog", effect: "deny", count: 2 }],
  });
  return true;
}
