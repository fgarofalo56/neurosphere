import { randomUUID } from "node:crypto";
import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

// Synthetic internal-state fixtures only. No external connector or captured content.
export const APPROVAL_DOMAIN = "commercial:e2e:sandbox:domain:finance";
export const APPROVAL_ENTITY = "commercial:e2e:catalog:agent_version:approval-draft";
const NOW = "2026-11-29T12:00:00Z";
function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { ...ctx.cors, "content-type": "application/json" });
  ctx.res.end(JSON.stringify(body));
}
export function registrationChecks(mode = "audit") {
  return ["registration_required", "required_owner", "required_approval"].map((kind) => ({
    check_id: `registration_${kind}`,
    status: kind === "required_approval" ? "warning" : "passed",
    detail: JSON.stringify({
      mode,
      matches:
        kind === "required_approval"
          ? [
              {
                policy_id: "registration-policy",
                policy_version: 3,
                rule_id: "approval-rule",
                effect: "audit",
                mode,
              },
            ]
          : [],
    }),
    evaluated_at: NOW,
    evidence_ids: [],
  }));
}
function action(entityId: string, body: Record<string, unknown>, suspend: boolean) {
  const id = `intent-${randomUUID()}`;
  return {
    intent: {
      schema_version: "1.2.0",
      intent_id: id,
      action_kind: suspend ? "agent_version_suspend" : "agent_version_approve",
      actor: { principal_id: "commercial:e2e:entra:person:maker", principal_type: "person" },
      customer_id: "e2e",
      domain_id: APPROVAL_DOMAIN,
      target: { canonical_id: entityId, entity_type: "agent_version" },
      target_version: "etag-approval-1",
      proposed_diff: {
        format: "json_patch",
        operations: [
          { op: "test", path: "/lifecycle_status", value: "draft" },
          { op: "replace", path: "/approval/state", value: suspend ? "suspended" : "approved" },
          ...(suspend
            ? [{ op: "replace", path: "/approval/reason_code", value: body["reason_code"] }]
            : [
                { op: "replace", path: "/lifecycle_status", value: "active" },
                { op: "replace", path: "/approval/policy_id", value: "registration-policy" },
                { op: "replace", path: "/approval/policy_version", value: 3 },
              ]),
        ],
      },
      prerequisite_results: registrationChecks(),
      evidence: Array.isArray(body["evidence"])
        ? body["evidence"].map((id: unknown) => ({
            evidence_id: id,
            ref: id,
            kind: "policy",
            observed_at: null,
          }))
        : [],
      state: "drafted",
      idempotency_key: body["idempotency_key"],
      channel: "button",
      dry_run: false,
      created_at: NOW,
      updated_at: NOW,
      confirmation_hash: null,
      confirmation_expires_at: null,
    },
    advisory: false,
    requires_approval: true,
    self_approval_forbidden: true,
    review_item_id: null,
    execution: null,
  };
}
export const handle: FeatureMockHandler = (ctx) => {
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const approval =
    /^\/api\/v1\/catalog\/approvals\/domains\/([^/]+)\/agent-versions\/([^/]+)(?:\/(submit|suspend))?$/.exec(
      url.pathname,
    );
  const entity = /^\/api\/v1\/catalog\/entities\/([^/]+)$/.exec(url.pathname);
  if (
    approval === null &&
    (entity === null || decodeURIComponent(entity[1] ?? "") !== APPROVAL_ENTITY)
  )
    return false;
  if (!ctx.authorized) {
    ctx.problem(401, "unauthorized");
    return true;
  }
  if (!ctx.readableDomains.includes(APPROVAL_DOMAIN)) {
    ctx.forbidden();
    return true;
  }
  if (entity !== null) {
    send(ctx, 200, {
      id: APPROVAL_ENTITY,
      entity_type: "agent_version",
      domain_id: APPROVAL_DOMAIN,
      display_name: "Approval draft",
      version: 1,
      etag: "etag-approval-1",
      lifecycle_status: "draft",
      updated_at: NOW,
    });
    return true;
  }
  if (approval !== null) {
    if (decodeURIComponent(approval[1] ?? "") !== APPROVAL_DOMAIN) {
      ctx.forbidden();
      return true;
    }
    const id = decodeURIComponent(approval[2] ?? "");
    if (ctx.req.method === "GET") {
      send(ctx, 200, {
        entity_id: id,
        approval: { state: "not_required" },
        open_intent: null,
        mode: "audit",
        prerequisite_results: registrationChecks(),
        effect: "neurosphere_state",
      });
    } else if (ctx.req.method === "POST" && approval[3] !== undefined) {
      if (ctx.role !== "steward") {
        ctx.forbidden();
        return true;
      }
      // The generic action mock is dispatched before feature handlers. Register the draft in
      // its existing store over loopback, just as ApprovalService calls the shared ActionApi.
      void ctx
        .readBody()
        .then(async (raw) => {
          const body = JSON.parse(raw) as Record<string, unknown>;
          const view = action(id, body, approval[3] === "suspend");
          const port = Number(process.env["NS_MOCK_API_PORT"] ?? 4010);
          const response = await fetch(
            `http://127.0.0.1:${port}/api/v1/actions/domains/${encodeURIComponent(APPROVAL_DOMAIN)}/intents`,
            {
              method: "POST",
              headers: {
                "content-type": "application/json",
                authorization: "Bearer ns-e2e-fake-token.Steward",
              },
              body: JSON.stringify(view.intent),
            },
          );
          const shared = (await response.json()) as { intent: Record<string, unknown> };
          send(ctx, response.status, {
            ...view,
            intent: {
              ...view.intent,
              ...shared.intent,
              evidence: view.intent.evidence,
              prerequisite_results: view.intent.prerequisite_results,
            },
          });
        })
        .catch(() => ctx.problem(503, "dependency_transient", "mock_action_unavailable"));
    } else ctx.problem(405, "invalid_schema");
    return true;
  }
  return false;
};
