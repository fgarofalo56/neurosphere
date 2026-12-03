import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-109 item 3 mock: `GET /api/v1/governance/trail?violation_id=` shaped after
 * `services/api/neurosphere_api/governance/trail/{models,router}.py`. Every id, hash and
 * timestamp is SYNTHETIC; like the real route it carries no interaction content.
 *
 * ERROR-PATH TRIGGERS (code / reason as the real server sends them)
 * - 401: no recognised token. 403 `forbidden`: any role but auditor and admin (the `audit.read`
 *   stand-in), and the violation `TRAIL_FORBIDDEN_ID` for them (member of the domain, no
 *   `audit.read` there).
 * - 422 `invalid_schema`: `violation_id` missing or not a UUID.
 * - 404 `not_found`: any other UUID (unknown or out of scope, indistinguishable by design).
 * - 503 `dependency_transient` reason `capability_unavailable`: `TRAIL_PLANE_OFF_ID`.
 * - `TRAIL_COMPLETE_ID`: ten present steps, chain verified.
 * - `TRAIL_PARTIAL_ID`: `notified` failed, `fix_*` and `violation_resolved` missing, chain NOT
 *   verified, truncated.
 */

export const TRAIL_PATH = "/api/v1/governance/trail";
export const TRAIL_DOMAIN = "commercial:e2e:sandbox:domain:finance";

export const TRAIL_COMPLETE_ID = "11111111-1111-4111-8111-111111111111";
export const TRAIL_PARTIAL_ID = "22222222-2222-4222-8222-222222222222";
export const TRAIL_FORBIDDEN_ID = "33333333-3333-4333-8333-333333333333";
export const TRAIL_PLANE_OFF_ID = "44444444-4444-4444-8444-444444444444";
export const TRAIL_UNKNOWN_ID = "99999999-9999-4999-8999-999999999999";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export const TRAIL_AGENT_VERSION = "commercial:e2e:catalog:agent_version:support-bot/v3";
export const TRAIL_INTENT_ID = "intent-trail-0001";
export const TRAIL_DECISION_ID = "decision-trail-0001";
export const TRAIL_INTERACTION_ID = "ix-trail-0001";
export const TRAIL_VIOLATION_CANONICAL = "commercial:e2e:govpolicy:violation:trail-0001";
export const TRAIL_NOTIFICATION_ID = "ntf-trail-0001";

const STEP_NAMES = [
  "registered",
  "approved",
  "captured",
  "classified",
  "violation_opened",
  "notified",
  "fix_proposed",
  "fix_approved",
  "fix_verified",
  "violation_resolved",
] as const;

type StepName = (typeof STEP_NAMES)[number];

function auditId(n: number): string {
  return `00000000-0000-4000-8000-${n.toString(16).padStart(12, "0")}`;
}

function refsFor(step: StepName): string[] {
  switch (step) {
    case "registered":
      return [TRAIL_AGENT_VERSION];
    case "approved":
    case "fix_proposed":
    case "fix_verified":
      return [TRAIL_INTENT_ID];
    case "captured":
    case "classified":
      return [TRAIL_INTERACTION_ID];
    case "violation_opened":
      return [TRAIL_VIOLATION_CANONICAL];
    case "notified":
      return [TRAIL_NOTIFICATION_ID];
    case "fix_approved":
      return [TRAIL_INTENT_ID, TRAIL_DECISION_ID];
    case "violation_resolved":
      return [TRAIL_VIOLATION_CANONICAL, TRAIL_INTENT_ID];
  }
}

function step(index: number, name: StepName, status: "present" | "missing" | "failed") {
  if (status === "missing") {
    return { step: name, status, at: null, audit_ids: [], actor: null, refs: [] };
  }
  const minute = String(index * 3).padStart(2, "0");
  return {
    step: name,
    status,
    at: `2026-12-01T09:${minute}:00.000000Z`,
    audit_ids: [auditId(index + 1)],
    actor: name === "notified" ? null : `psn-trail-actor-${index % 3}`,
    refs: refsFor(name),
  };
}

function trail(violationId: string, partial: boolean): Record<string, unknown> {
  const steps = STEP_NAMES.map((name, i) => {
    if (!partial) return step(i, name, "present");
    if (name === "notified") return step(i, name, "failed");
    if (i >= 6) return step(i, name, "missing");
    return step(i, name, "present");
  });
  return {
    violation_id: violationId,
    domain_id: TRAIL_DOMAIN,
    steps,
    complete: !partial,
    chain_verified: !partial,
    truncated: partial,
  };
}

function json(ctx: FeatureMockContext, status: number, body: unknown, type = "application/json") {
  ctx.res.writeHead(status, { "content-type": type, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function problem(
  ctx: FeatureMockContext,
  status: number,
  code: string,
  reason: string,
  title: string,
): void {
  json(
    ctx,
    status,
    {
      schema_version: "1.0.0",
      type: `https://neurosphere.invalid/problems/${code.replaceAll("_", "-")}`,
      title,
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

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const requestUrl = (ctx as { url?: URL }).url;
  if (requestUrl === undefined || requestUrl.pathname !== TRAIL_PATH) return false;
  if (ctx.req.method !== "GET") {
    json(ctx, 405, { error: "method not allowed" });
    return true;
  }
  if (!ctx.authorized) {
    json(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  if (ctx.role !== "auditor" && ctx.role !== "admin") {
    problem(ctx, 403, "forbidden", "permission_missing", "Forbidden");
    return true;
  }
  const id = ctx.url.searchParams.get("violation_id") ?? "";
  if (!UUID.test(id)) {
    problem(ctx, 422, "invalid_schema", "invalid_violation_id", "Invalid violation id");
    return true;
  }
  switch (id) {
    case TRAIL_COMPLETE_ID:
      json(ctx, 200, trail(id, false));
      return true;
    case TRAIL_PARTIAL_ID:
      json(ctx, 200, trail(id, true));
      return true;
    case TRAIL_FORBIDDEN_ID:
      problem(ctx, 403, "forbidden", "permission_missing", "Forbidden");
      return true;
    case TRAIL_PLANE_OFF_ID:
      problem(
        ctx,
        503,
        "dependency_transient",
        "capability_unavailable",
        "Governance plane unavailable",
      );
      return true;
    default:
      problem(ctx, 404, "not_found", "violation_not_found", "Not found");
      return true;
  }
};
