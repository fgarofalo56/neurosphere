import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-119 item 5: who-could mock (SYNTHETIC data only). Imitates the outcomes of
 * services/api/neurosphere_api/catalog/access/could/router.py:
 *
 *   POST /api/v1/catalog/access/could
 *
 * Deterministic triggers:
 * - `classifications: ["restricted"]` answers a partial-coverage result that also truncates
 *   (`max_rows`), so a banner path is reachable;
 * - `domain_ids` containing COULD_DOMAIN_FORBIDDEN answers 403 forbidden;
 * - `sensitivity_categories: ["phi"]` answers no collected identity: coverage and no rows.
 * Every call needs a token (401 otherwise).
 */

const PREFIX = "commercial:e2e:catalog:";
const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const NOW = "2026-10-20T12:00:00Z";

export const COULD_DOMAIN_FORBIDDEN = "commercial:e2e:sandbox:domain:restricted";
export const COULD_ASSET = `${PREFIX}grounding_source:ledger-store`;
export const COULD_SUBJECT = `${PREFIX}agent:budget-bot`;
export const COULD_IDENTITY = `${PREFIX}workload_identity:budget-bot-mi`;

const STATEMENT =
  "Permissions inside data services (database roles, row-level rules) are mostly not collected, so this list can miss access NeuroSphere cannot see.";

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

function strings(value: unknown): string[] {
  return Array.isArray(value) ? (value as string[]) : [];
}

function row() {
  return {
    asset_id: COULD_ASSET,
    asset_name: "Ledger store",
    sensitivity_source: "curated",
    subject_id: COULD_SUBJECT,
    subject_type: "agent",
    subject_name: "Budget bot",
    subject_domain_id: DOMAIN,
    identity_id: COULD_IDENTITY,
    identity_name: "budget-bot-mi",
    identity_kind: "managed_identity",
    identity_collection: "collected",
    runs_as_edge_id: `${PREFIX}edge:runs_as:budget-bot`,
    entitled_to_edge_id: `${PREFIX}edge:entitled_to:budget-bot`,
    grant_kind: "azure_rbac",
    role_or_permission: "Storage Blob Data Contributor",
    access: "write",
    plane: "data",
    scope_ref: null,
    source: "azure_rbac",
    first_observed: NOW,
    last_observed: NOW,
    did: false,
    did_modes: [],
    evidence_ids: [
      `${PREFIX}edge:entitled_to:budget-bot`,
      `${PREFIX}edge:runs_as:budget-bot`,
      COULD_IDENTITY,
    ],
  };
}

function response(body: Record<string, unknown>) {
  const none = strings(body["sensitivity_categories"]).includes("phi");
  const partial = strings(body["classifications"]).includes("restricted");
  return {
    rows: none ? [] : [row()],
    assets: none
      ? []
      : [
          {
            id: COULD_ASSET,
            display_name: "Ledger store",
            domain_id: DOMAIN,
            classification: "restricted",
            residency_region: "swedencentral",
            contains_personal_data: true,
            sensitivity_categories: ["pii"],
            sensitivity_source: "curated",
          },
        ],
    unassessed_assets: null,
    unassessed_count: null,
    truncated: partial,
    truncated_reason: partial ? "max_rows" : null,
    assets_scanned: 1,
    bound: { max_assets: 500, max_rows: 1000, timeout_ms: 5000 },
    coverage: {
      state: none ? "not_collected" : "partial",
      identities_by_state: none ? { not_collected: 2 } : { collected: 1, not_collected: 1 },
      subjects_without_identity: 1,
      subjects_checked: 3,
      subjects_check_truncated: false,
      planes_collected: none ? [] : ["azure_rbac"],
      oldest_collected_at: none ? null : "2026-10-19T08:00:00Z",
      newest_collected_at: none ? null : "2026-10-20T08:00:00Z",
      data_plane_statement: STATEMENT,
    },
    label_coverage: { state: "not_connected", systems: [] },
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  if (url.pathname !== "/api/v1/catalog/access/could" || (ctx.req.method ?? "GET") !== "POST") {
    return false;
  }
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  void ctx.readBody().then((raw) => {
    const body = parse(raw);
    if (strings(body["domain_ids"]).includes(COULD_DOMAIN_FORBIDDEN)) {
      ctx.forbidden();
      return;
    }
    send(ctx, 200, response(body));
  });
  return true;
};
