import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-79 item 4 mock: the read-only quarantine admin routes (services/api/openapi.json).
 *
 * - `GET /api/v1/admin/quarantine?reason&date&limit&cursor` answers `{items, next_cursor,
 *   truncated}`. With no filter the first page holds two records, `next_cursor` is set and
 *   `truncated` is true; the cursor page holds the third record. A `reason` filter narrows the
 *   list; a `date` other than the seed date answers an empty page.
 * - `GET /api/v1/admin/quarantine/{doc_id}` answers the record (a parsed payload, or its hash and
 *   size), or 404 `quarantine_record_not_found`.
 *
 * The admin persona only (customer-level `config.manage`); any other persona gets 403
 * `customer_scope_required`. Any other method is 405: there is no write route. Every id and value
 * is SYNTHETIC; no record carries a message body.
 */

export const QUARANTINE_API = "/api/v1/admin/quarantine";
export const QUARANTINE_DATE = "2026-12-02";
export const QUARANTINE_DOC_PAYLOAD = "a".repeat(64);
export const QUARANTINE_DOC_HASHED = "b".repeat(64);
export const QUARANTINE_DOC_RETRY = "c".repeat(64);
export const QUARANTINE_SHA256 = "d".repeat(64);

interface Item {
  doc_id: string;
  /** One of the closed `QuarantineReason` values (workers/ingestion/reasons.py). */
  reason:
    | "invalid_wire"
    | "depth_exceeded"
    | "invalid_schema"
    | "unsupported_schema_version"
    | "body_field_present"
    | "cloud_mismatch"
    | "retry_budget_exhausted";
  attempts: number;
  quarantined_at: string;
  source_id: string | null;
  event_id: string | null;
  replayed: boolean;
}

const ITEMS: readonly Item[] = [
  {
    doc_id: QUARANTINE_DOC_PAYLOAD,
    reason: "invalid_schema",
    attempts: 1,
    quarantined_at: `${QUARANTINE_DATE}T09:30:00Z`,
    source_id: "src-e2e-agent",
    event_id: "evt-e2e-1",
    replayed: false,
  },
  {
    doc_id: QUARANTINE_DOC_HASHED,
    reason: "invalid_wire",
    attempts: 1,
    quarantined_at: `${QUARANTINE_DATE}T09:31:00Z`,
    source_id: null,
    event_id: null,
    replayed: false,
  },
  {
    doc_id: QUARANTINE_DOC_RETRY,
    reason: "retry_budget_exhausted",
    attempts: 3,
    quarantined_at: `${QUARANTINE_DATE}T09:32:00Z`,
    source_id: "src-e2e-agent",
    event_id: "evt-e2e-3",
    replayed: true,
  },
];

const CURSOR = QUARANTINE_DOC_HASHED;

function record(item: Item): Record<string, unknown> {
  const hashOnly = item.doc_id === QUARANTINE_DOC_HASHED;
  return {
    ...item,
    partition_id: "0",
    offset: "1024",
    sequence_number: 17,
    enqueued_time: `${QUARANTINE_DATE}T09:29:59Z`,
    customer_id: hashOnly ? null : "e2e-customer",
    payload: hashOnly ? null : { event_id: item.event_id, note: "synthetic <b>not markup</b>" },
    payload_sha256: hashOnly ? QUARANTINE_SHA256 : null,
    payload_bytes: hashOnly ? 2048 : null,
  };
}

function reply(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function list(url: URL): Record<string, unknown> {
  const reason = url.searchParams.get("reason");
  const date = url.searchParams.get("date");
  const cursor = url.searchParams.get("cursor");
  if (date !== null && date !== QUARANTINE_DATE) {
    return { items: [], next_cursor: null, truncated: false };
  }
  if (reason !== null) {
    const items = ITEMS.filter((item) => item.reason === reason);
    return { items, next_cursor: null, truncated: false };
  }
  if (cursor === CURSOR) {
    return { items: ITEMS.slice(2), next_cursor: null, truncated: false };
  }
  return { items: ITEMS.slice(0, 2), next_cursor: CURSOR, truncated: true };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  if (path !== QUARANTINE_API && !path.startsWith(`${QUARANTINE_API}/`)) return false;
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
  if (path === QUARANTINE_API) {
    reply(ctx, 200, list(url));
    return true;
  }
  const id = decodeURIComponent(path.slice(QUARANTINE_API.length + 1));
  const found = ITEMS.find((item) => item.doc_id === id);
  if (found === undefined) {
    ctx.problem(404, "not_found", "quarantine_record_not_found", "quarantine record not found");
  } else {
    reply(ctx, 200, record(found));
  }
  return true;
};
