import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-120 item 6 mock: the customer label routes (services/api/openapi.json). SYNTHETIC data only.
 *
 * - `GET  /api/v1/catalog/labels/domains/{d}/status` answers one `purview` row, not connected,
 *   with the `retiring` limitation and the end-of-support date, so the banner never reads as
 *   complete.
 * - `GET  /api/v1/catalog/labels/domains/{d}/mappings` answers the stored mappings (none at first).
 * - `GET  /api/v1/catalog/labels/domains/{d}/unmapped` answers two labels no mapping covers.
 * - `PUT  /api/v1/catalog/labels/domains/{d}/mappings/{id}` creates (no `If-Match`) or replaces
 *   (`If-Match` must be the stored ETag, else 409 `stale_version`; a missing one on a replace is
 *   422 `precondition_required`). A mapping with an empty category list is 422 `invalid_schema`.
 *   The domain `commercial:e2e:sandbox:domain:restricted` answers 403 on every route.
 *
 * Every route needs a token (401 otherwise). Any other persona than steward or admin gets 403 on
 * the PUT. State is per process, so a spec that saves a mapping sees it on the next read.
 */

export const LABELS_API = "/api/v1/catalog/labels";
export const LABELS_FORBIDDEN_DOMAIN = "commercial:e2e:sandbox:domain:restricted";
const NOW = "2026-12-18T09:00:00Z";

interface Entry {
  label_kind: string;
  label_id: string;
  sensitivity_categories: string[];
  classification: string | null;
}
interface Stored {
  mapping_id: string;
  domain_id: string;
  system: string;
  version: number;
  entries: Entry[];
}

const stored = new Map<string, Stored>();

const etagOf = (s: Stored): string => `"label-mapping-${String(s.version)}"`;

function view(s: Stored): Record<string, unknown> {
  return { ...s, etag: etagOf(s), updated_at: NOW };
}

function send(
  ctx: FeatureMockContext,
  status: number,
  body: unknown,
  headers: Record<string, string> = {},
): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ...ctx.cors, ...headers });
  ctx.res.end(JSON.stringify(body));
}

function status(): Record<string, unknown> {
  return {
    state: "not_connected",
    truncated: false,
    systems: [
      {
        system: "purview",
        state: "not_connected",
        reason: "not_configured",
        assets_matched: 0,
        assets_in_scope: 3,
        unmapped_labels: 0,
        last_success: null,
        limitations: ["retiring"],
        end_of_support: "2027-11-12",
      },
    ],
  };
}

const UNMAPPED = [
  {
    system: "purview",
    label_kind: "sensitivity_label",
    label_id: "synthetic-label-confidential",
    label_name: "Confidential",
    assets: 2,
  },
  {
    system: "purview",
    label_kind: "classification",
    label_id: "synthetic-classification-ssn",
    label_name: "Synthetic national id",
    assets: 1,
  },
];

function validEntries(value: unknown): Entry[] | null {
  if (!Array.isArray(value)) return null;
  const entries: Entry[] = [];
  for (const raw of value as Record<string, unknown>[]) {
    const cats = raw["sensitivity_categories"];
    if (!Array.isArray(cats) || cats.length < 1 || typeof raw["label_id"] !== "string") return null;
    entries.push({
      label_kind: String(raw["label_kind"]),
      label_id: raw["label_id"],
      sensitivity_categories: cats as string[],
      classification: typeof raw["classification"] === "string" ? raw["classification"] : null,
    });
  }
  return entries;
}

async function put(ctx: FeatureMockContext, domain: string, mappingId: string): Promise<void> {
  if (ctx.role !== "admin" && ctx.role !== "steward") {
    ctx.problem(403, "forbidden", undefined, "label mappings need the steward role");
    return;
  }
  let body: Record<string, unknown>;
  try {
    body = JSON.parse((await ctx.readBody()) || "{}") as Record<string, unknown>;
  } catch {
    ctx.problem(422, "invalid_schema", "invalid_json", "the body is not JSON");
    return;
  }
  const entries = validEntries(body["entries"]);
  if (entries === null || typeof body["system"] !== "string") {
    ctx.problem(422, "invalid_schema", "invalid_mapping", "every label needs a category");
    return;
  }
  const key = `${domain}|${mappingId}`;
  const current = stored.get(key);
  const header = ctx.req.headers["if-match"];
  if (current !== undefined) {
    if (typeof header !== "string") {
      ctx.problem(422, "invalid_schema", "precondition_required", "If-Match is required");
      return;
    }
    if (header !== etagOf(current)) {
      ctx.problem(409, "stale_version", "etag_mismatch", "the mapping changed");
      return;
    }
  }
  const next: Stored = {
    mapping_id: mappingId,
    domain_id: domain,
    system: body["system"],
    version: (current?.version ?? 0) + 1,
    entries,
  };
  stored.set(key, next);
  send(ctx, current === undefined ? 201 : 200, view(next), { etag: etagOf(next) });
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  if (!path.startsWith(`${LABELS_API}/`)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const match = /^\/domains\/([^/]+)\/(status|mappings|unmapped)(?:\/([^/]+))?$/.exec(
    path.slice(LABELS_API.length),
  );
  if (match === null) {
    ctx.problem(404, "not_found", undefined, "no such label route");
    return true;
  }
  const domain = decodeURIComponent(match[1] ?? "");
  const kind = match[2];
  if (domain === LABELS_FORBIDDEN_DOMAIN) {
    ctx.problem(403, "forbidden", "domain_scope", "no access to this domain");
    return true;
  }
  const method = ctx.req.method;
  if (method === "PUT" && kind === "mappings" && match[3] !== undefined) {
    void put(ctx, domain, decodeURIComponent(match[3]));
    return true;
  }
  if (method !== "GET" || match[3] !== undefined) {
    ctx.problem(405, "method_not_allowed", undefined, "not a label route method");
    return true;
  }
  if (kind === "status") send(ctx, 200, status());
  else if (kind === "mappings") {
    const items = [...stored.values()].filter((s) => s.domain_id === domain).map(view);
    send(ctx, 200, { items });
  } else send(ctx, 200, { items: UNMAPPED, truncated: false });
  return true;
};
