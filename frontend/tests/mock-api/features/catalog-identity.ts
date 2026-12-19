import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-118: catalog identity mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/catalog/identity/router.py:
 *
 *   POST /api/v1/catalog/identity/domains/{domain}/run-as
 *   GET  /api/v1/catalog/identity/domains/{domain}/subjects/{entity_id}
 *
 * Deterministic triggers (stateless, repeatable):
 * - a subject id ending in `:identity-partial` answers one identity collected `partial`
 *   (`surface_not_enabled`) with one entitlement; `:identity-none` answers no identity;
 *   `:identity-forbidden` answers 404 `subject_not_found`; any other subject answers one
 *   identity `not_collected`;
 * - a run-as body without client_id and resource_id, or with a client_id that is not a GUID,
 *   answers 422 `invalid_identity_ref`; a viewer persona answers 403 `domain_not_curatable`.
 * Every route needs a token (401 otherwise).
 */

const PREFIX = "commercial:e2e:entra:";
const NOW = "2026-12-18T08:00:00Z";
const CLIENT = "00000000-0000-4000-8000-0000000000a1";
const GUID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;

export const IDENTITY_SUBJECT_PARTIAL_SUFFIX = ":identity-partial";
export const IDENTITY_SUBJECT_NONE_SUFFIX = ":identity-none";
export const IDENTITY_SUBJECT_FORBIDDEN_SUFFIX = ":identity-forbidden";

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function parse(raw: string): Record<string, unknown> {
  try {
    const value: unknown = JSON.parse(raw === "" ? "{}" : raw);
    return typeof value === "object" && value !== null && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

function identity(subject: string, partial: boolean): Record<string, unknown> {
  return {
    identity_id: `${PREFIX}workload_identity:c-synthetic`,
    display_name: "Synthetic bot identity",
    identity_kind: "managed_identity_user",
    client_id: CLIENT,
    resource_id: null,
    discovery: "declared",
    runs_as_edge_id: `${PREFIX}runs_as:synthetic`,
    runs_as_status: "asserted",
    collection: partial ? "partial" : "not_collected",
    collection_reason: partial ? "surface_not_enabled" : null,
    collected_at: partial ? NOW : null,
    planes: partial ? ["azure_rbac", "directory"] : [],
    unmatched_targets: partial ? 1 : null,
    entitlements: partial
      ? [
          {
            edge_id: `${PREFIX}entitled_to:synthetic`,
            target_id: "commercial:e2e:foundry:grounding_source:ledger-store",
            target_type: "grounding_source",
            target_name: "Ledger store",
            grant_kind: "azure_role_assignment",
            role_or_permission: "Storage Blob Data Reader",
            scope_ref: "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo",
            plane: "data",
            access: "read",
            access_reason: null,
            source: "arm",
            first_observed: NOW,
            last_observed: NOW,
            valid_to: null,
          },
        ]
      : [],
    entitlements_truncated: false,
    subject,
  };
}

function view(ctx: FeatureMockContext, domain: string, subject: string): void {
  if (subject.endsWith(IDENTITY_SUBJECT_FORBIDDEN_SUFFIX)) {
    ctx.problem(404, "not_found", "subject_not_found", "the subject was not found");
    return;
  }
  const none = subject.endsWith(IDENTITY_SUBJECT_NONE_SUFFIX);
  const partial = subject.endsWith(IDENTITY_SUBJECT_PARTIAL_SUFFIX);
  const { subject: _drop, ...one } = identity(subject, partial);
  void _drop;
  send(ctx, 200, {
    subject_id: subject,
    identities: none ? [] : [one],
    truncated: false,
    domain_ids: [domain],
  });
}

function declare(ctx: FeatureMockContext, domain: string, body: Record<string, unknown>): void {
  if (ctx.role === "viewer") {
    ctx.problem(403, "forbidden", "domain_not_curatable", "the domain is not curatable");
    return;
  }
  const client = typeof body.client_id === "string" ? body.client_id : undefined;
  const resource = typeof body.resource_id === "string" ? body.resource_id : undefined;
  if (
    (client === undefined && resource === undefined) ||
    (client !== undefined && !GUID.test(client))
  ) {
    ctx.problem(
      422,
      "invalid_schema",
      "invalid_identity_ref",
      "a client id or resource id is required",
    );
    return;
  }
  const subject = typeof body.subject_id === "string" ? body.subject_id : "";
  send(ctx, 201, {
    identity: {
      id: `${PREFIX}workload_identity:c-synthetic`,
      entity_type: "workload_identity",
      domain_id: domain,
      display_name: "Synthetic bot identity",
      identity_kind: body.identity_kind,
      client_id: client?.toLowerCase() ?? null,
      resource_id: resource ?? null,
      discovery: "declared",
    },
    edge: {
      id: `${PREFIX}runs_as:synthetic`,
      relation_type: "runs_as",
      source_id: subject,
      target_id: `${PREFIX}workload_identity:c-synthetic`,
      status: "asserted",
    },
    identity_created: true,
    edge_created: true,
  });
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const match = /^\/api\/v1\/catalog\/identity\/domains\/([^/]+)\/(run-as|subjects\/(.+))$/.exec(
    url.pathname,
  );
  if (match === null) return false;
  const method = ctx.req.method ?? "GET";
  const domain = decodeURIComponent(match[1] ?? "");
  const isRunAs = match[2] === "run-as";
  if (isRunAs !== (method === "POST")) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  if (!isRunAs) {
    view(ctx, domain, decodeURIComponent(match[3] ?? ""));
    return true;
  }
  void ctx.readBody().then((raw) => {
    declare(ctx, domain, parse(raw));
  });
  return true;
};
