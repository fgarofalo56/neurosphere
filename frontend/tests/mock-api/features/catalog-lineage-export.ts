import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-121 item 5 mock: the lineage export routes (services/api/openapi.json). SYNTHETIC data only.
 *
 * - `GET  /api/v1/catalog/lineage-export/domains/{d}/preview?target_system=` answers one asserted
 *   `reads` edge with the object names a Unity push would create. Push-back is never available in
 *   the mock (`lineage_push_disabled` for Unity, retiring for Purview), as on a fresh stack.
 * - `POST /api/v1/catalog/lineage-export/domains/{d}/drafts` answers a drafted advisory
 *   `lineage_push` intent (201; 403 for a viewer).
 *   The domain `commercial:e2e:sandbox:domain:restricted` answers 403 on every route.
 *
 * Every route needs a token (401 otherwise).
 */

export const LINEAGE_EXPORT_API = "/api/v1/catalog/lineage-export";
const FORBIDDEN_DOMAIN = "commercial:e2e:sandbox:domain:restricted";
const EXPORT_ID = "lx-5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e";
const META = "ns_5e5e5e5e5e5e_7a7a7a7a7a7a";

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function preview(domain: string, system: string, inferred: boolean): Record<string, unknown> {
  const unity = system === "unity_catalog";
  return {
    domain_id: domain,
    target_system: system,
    include_inferred: inferred,
    export_id: EXPORT_ID,
    digest: "5e".repeat(32),
    edges: [
      {
        source_id: "commercial:e2e:foundry:agent:synthetic-bot",
        target_id: "commercial:e2e:foundry:grounding_source:synthetic-orders",
        relation_type: "reads",
        external_target_ref: "main.synthetic.orders",
        status: "asserted",
        evidence_count: 1,
      },
    ],
    planned: unity
      ? [
          { kind: "external_metadata", name: META },
          { kind: "relationship", name: `main.synthetic.orders -> ${META}` },
        ]
      : [],
    skipped: {},
    truncated: false,
    availability: {
      system,
      available: false,
      reason: unity ? "lineage_push_disabled" : "retiring (end of support 2027-11-12)",
    },
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  if (!path.startsWith(`${LINEAGE_EXPORT_API}/`)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const match = /^\/domains\/([^/]+)\/(preview|drafts)$/.exec(
    path.slice(LINEAGE_EXPORT_API.length),
  );
  if (match === null) {
    ctx.problem(404, "not_found", undefined, "no such lineage export route");
    return true;
  }
  const domain = decodeURIComponent(match[1] ?? "");
  if (domain === FORBIDDEN_DOMAIN) {
    ctx.problem(403, "forbidden", "domain_scope", "no access to this domain");
    return true;
  }
  const method = ctx.req.method;
  if (match[2] === "preview" && method === "GET") {
    const system = url.searchParams.get("target_system") ?? "unity_catalog";
    send(ctx, 200, preview(domain, system, url.searchParams.get("include_inferred") === "true"));
    return true;
  }
  if (match[2] === "drafts" && method === "POST") {
    if (ctx.role !== "admin" && ctx.role !== "steward") {
      ctx.problem(403, "forbidden", "permission_missing", "drafting needs action.propose");
      return true;
    }
    send(ctx, 201, {
      intent: { intent_id: "synthetic-intent-lx-01", action_kind: "lineage_push" },
      advisory: true,
    });
    return true;
  }
  ctx.problem(405, "method_not_allowed", undefined, "not a lineage export route method");
  return true;
};
