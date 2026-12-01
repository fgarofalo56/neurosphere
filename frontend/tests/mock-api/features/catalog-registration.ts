import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-76 mocks: version history, version diff and edge assertion. Shapes and reason codes follow
 * services/api/neurosphere_api/catalog/revisions/ and catalog/edges/ exactly. Synthetic
 * internal-state fixtures only. Item 6 adds `GET /catalog/undeclared-agents` (two draft agents,
 * `undeclared-alpha` and `undeclared-beta`, also served by the entity GET so Register can open the
 * edit form) and `GET /catalog/completeness` (8 agents; owner 75%, version 63%, tags 88%, all
 * three 50%, top-level `ratio` 0.5).
 *
 * Fixture entities (ids under `commercial:e2e:catalog:`):
 * - `agent:history-agent`: revisions 4, 2 and 1 stored, version 3 is a gap.
 * - `agent:no-history-agent`: the revision store is unconfigured (503 `revisions_unconfigured`).
 * - any other `commercial:e2e:catalog:` id: a legacy entity, one `reconstructed` revision.
 * - slug starting `missing-`: 404 `entity_not_found` (versions) or `source_not_found` /
 *   `target_not_found` (edge-assertions); slug `other-domain`: 403 `domain_not_curatable`.
 */
export const REG_DOMAIN = "commercial:e2e:sandbox:domain:finance";
const PREFIX = "commercial:e2e:catalog:";
export const REG_HISTORY_AGENT = `${PREFIX}agent:history-agent`;
export const REG_NO_HISTORY_AGENT = `${PREFIX}agent:no-history-agent`;
const NOW = "2026-11-30T12:00:00Z";
const CURRENT_VERSION = 4;
const MAX_PAGE = 100;

const FIELD_CHANGES: Readonly<Record<number, readonly string[]>> = {
  1: ["display_name", "platform", "source_id"],
  2: ["capabilities", "tags"],
  4: ["environment"],
};

interface Snapshot {
  readonly display_name: string;
  readonly environment: string;
  readonly capabilities: readonly string[];
  readonly tags: readonly string[];
}

const SNAPSHOTS: Readonly<Record<number, Snapshot>> = {
  1: {
    display_name: "History agent",
    environment: "unknown",
    capabilities: ["document.summarize"],
    tags: ["finance"],
  },
  2: {
    display_name: "History agent",
    environment: "unknown",
    capabilities: ["document.summarize", "ledger.query"],
    tags: ["finance", "beta"],
  },
  4: {
    display_name: "History agent",
    environment: "production",
    capabilities: ["document.summarize", "ledger.query"],
    tags: ["finance", "beta"],
  },
};

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { ...ctx.cors, "content-type": "application/json" });
  ctx.res.end(JSON.stringify(body));
}

function revisionRecord(entityId: string, version: number, operation: string) {
  const snapshot = SNAPSHOTS[version];
  return {
    schema_version: "1.0.0",
    revision_id: `${entityId}@${String(version)}`,
    entity_id: entityId,
    entity_type: "agent",
    entity_version: version,
    previous_version: version === 1 ? null : version - 1,
    cloud: "commercial",
    customer_id: "e2e",
    domain_id: REG_DOMAIN,
    operation,
    recorded_at: NOW,
    recorded_by: operation === "create" ? "pseudo-steward-1" : "pseudo-steward-2",
    changed_fields: [...(FIELD_CHANGES[version] ?? [])],
    change_reason: null,
    audit_id: null,
    correlation_id: null,
    body_sha256: "0".repeat(64),
    body: snapshot === undefined ? {} : { ...snapshot },
  };
}

function slugOf(id: string): string {
  return id.split(":").slice(4).join(":");
}

/** Mirrors `_gaps` in revisions/router.py: between stored versions, newest side on page one. */
function gapsOf(versions: readonly number[], firstPage: boolean): number[] {
  const out: number[] = [];
  if (firstPage && versions.length > 0 && (versions[0] ?? 0) < CURRENT_VERSION) {
    for (let v = CURRENT_VERSION; v > (versions[0] ?? 0); v -= 1) out.push(v);
  }
  for (let i = 0; i + 1 < versions.length; i += 1) {
    for (let v = (versions[i] ?? 0) - 1; v > (versions[i + 1] ?? 0); v -= 1) out.push(v);
  }
  return out.slice(0, MAX_PAGE);
}

function listVersions(ctx: FeatureMockContext, url: URL): void {
  const entityId = url.searchParams.get("entity_id") ?? "";
  const slug = slugOf(entityId);
  if (entityId === REG_NO_HISTORY_AGENT) {
    ctx.problem(503, "dependency_transient", "revisions_unconfigured", "No revision store.");
    return;
  }
  if (!entityId.startsWith(PREFIX) || slug.startsWith("missing-")) {
    ctx.problem(404, "not_found", "entity_not_found", "Entity not found.");
    return;
  }
  const limit = Number(url.searchParams.get("limit") ?? "50");
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_PAGE) {
    ctx.problem(422, "invalid_schema", undefined, "limit must be 1 to 100.");
    return;
  }
  if (entityId !== REG_HISTORY_AGENT) {
    send(ctx, 200, {
      items: [
        {
          revision: { ...revisionRecord(entityId, 1, "update"), recorded_by: null, body: {} },
          reconstructed: true,
        },
      ],
      next_cursor: null,
      gaps: [],
    });
    return;
  }
  const cursor = url.searchParams.get("cursor");
  const below = cursor === null ? Number.POSITIVE_INFINITY : Number(cursor.replace("v", ""));
  if (cursor !== null && !/^v\d+$/.test(cursor)) {
    ctx.problem(422, "invalid_schema", "invalid_cursor", "The cursor is not valid.");
    return;
  }
  const stored = [4, 2, 1].filter((v) => v < below);
  const page = stored.slice(0, limit);
  const more = stored.length > page.length;
  send(ctx, 200, {
    items: page.map((v) => ({
      revision: revisionRecord(entityId, v, v === 1 ? "create" : "update"),
      reconstructed: false,
    })),
    next_cursor: more ? `v${String(page[page.length - 1] ?? 0)}` : null,
    gaps: gapsOf(page, cursor === null),
  });
}

function diffVersions(ctx: FeatureMockContext, url: URL): void {
  const entityId = url.searchParams.get("entity_id") ?? "";
  const from = Number(url.searchParams.get("from"));
  const to = Number(url.searchParams.get("to"));
  if (entityId === REG_NO_HISTORY_AGENT) {
    ctx.problem(503, "dependency_transient", "revisions_unconfigured", "No revision store.");
    return;
  }
  if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to < 1 || from >= to) {
    ctx.problem(422, "invalid_schema", "revision_range_invalid", "from must be lower than to.");
    return;
  }
  if (!entityId.startsWith(PREFIX) || slugOf(entityId).startsWith("missing-")) {
    ctx.problem(404, "not_found", "entity_not_found", "Entity not found.");
    return;
  }
  const older = SNAPSHOTS[from];
  const newer = SNAPSHOTS[to];
  if (entityId !== REG_HISTORY_AGENT || older === undefined || newer === undefined) {
    ctx.problem(404, "not_found", "revision_not_found", "Revision not found.");
    return;
  }
  const added = (a: readonly string[], b: readonly string[]) => b.filter((x) => !a.includes(x));
  const changes =
    older.environment === newer.environment
      ? []
      : [
          {
            path: "/environment",
            op: "changed",
            before: older.environment,
            after: newer.environment,
          },
        ];
  send(ctx, 200, {
    schema_version: "1.0.0",
    entity_id: entityId,
    entity_type: "agent",
    from_version: from,
    to_version: to,
    changes: [
      ...changes,
      ...(added(older.capabilities, newer.capabilities).length > 0
        ? [
            {
              path: "/capabilities",
              op: "changed",
              before: [...older.capabilities],
              after: [...newer.capabilities],
            },
          ]
        : []),
    ],
    capability_changes: {
      added: added(older.capabilities, newer.capabilities),
      removed: added(newer.capabilities, older.capabilities),
    },
    tag_changes: {
      added: added(older.tags, newer.tags),
      removed: added(newer.tags, older.tags),
    },
    truncated: false,
  });
}

const OWNED_BY_SOURCES = [
  "agent",
  "tool",
  "service",
  "model_deployment",
  "grounding_source",
] as const;
const ALLOWED: Readonly<Record<string, { sources: readonly string[]; target: string }>> = {
  owned_by: { sources: OWNED_BY_SOURCES, target: "owner" },
  reads: { sources: ["agent"], target: "grounding_source" },
  writes: { sources: ["agent"], target: "grounding_source" },
};
const KEYS = ["relation_type", "source_id", "target_id"];
const edgeStore = new Map<string, unknown>();
function typeOf(id: string): string {
  return id.split(":")[3] ?? "";
}

function validId(id: unknown): id is string {
  return typeof id === "string" && id.split(":").length >= 5 && id.length <= 512;
}

function assertEdge(ctx: FeatureMockContext, raw: string): void {
  let body: Record<string, unknown>;
  try {
    body = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    ctx.problem(422, "invalid_schema", undefined, "The body is not valid JSON.");
    return;
  }
  if (Object.keys(body).some((k) => !KEYS.includes(k)) || KEYS.some((k) => !(k in body))) {
    ctx.problem(422, "invalid_schema", undefined, "Unexpected or missing field.");
    return;
  }
  const relation = body["relation_type"];
  const source = body["source_id"];
  const target = body["target_id"];
  if (!validId(source) || !validId(target)) {
    ctx.problem(422, "invalid_schema", "invalid_entity_id", "An id is not a valid entity id.");
    return;
  }
  if (typeof relation !== "string" || ALLOWED[relation] === undefined) {
    ctx.problem(422, "invalid_schema", "relation_not_allowed", "Relation not allowed.");
    return;
  }
  const rule = ALLOWED[relation];
  if (rule === undefined) return;
  const [cloud, customer] = source.split(":");
  const [tCloud, tCustomer] = target.split(":");
  if (cloud !== "commercial" || customer !== "e2e" || tCloud !== cloud || tCustomer !== customer) {
    ctx.problem(403, "forbidden", "scope_mismatch", "An id names another customer or cloud.");
    return;
  }
  if (!rule.sources.includes(typeOf(source))) {
    ctx.problem(422, "invalid_schema", "source_type_not_allowed", "Source type not allowed.");
    return;
  }
  if (typeOf(target) !== rule.target) {
    ctx.problem(422, "invalid_schema", "target_type_not_allowed", "Target type not allowed.");
    return;
  }
  if (ctx.role !== "steward" || slugOf(source) === "other-domain") {
    ctx.problem(403, "forbidden", "domain_not_curatable", "You cannot curate this domain.");
    return;
  }
  if (slugOf(source).startsWith("missing-")) {
    ctx.problem(404, "not_found", "source_not_found", "Source not found.");
    return;
  }
  if (slugOf(target).startsWith("missing-")) {
    ctx.problem(404, "not_found", "target_not_found", "Target not found.");
    return;
  }
  const id = `commercial:e2e:edge:${slugOf(source)}:${relation}:${slugOf(target)}`;
  const existing = edgeStore.get(id);
  if (existing !== undefined) {
    send(ctx, 200, { edge: existing, created: false });
    return;
  }
  const edge = {
    schema_version: "1.0.0",
    id,
    relation_type: relation,
    version: 1,
    etag: `etag-${id}`,
    source_id: source,
    target_id: target,
    cloud: "commercial",
    customer_id: "e2e",
    domain_id: REG_DOMAIN,
    provenance: { method: "declared", source_id: "catalog-api", recorded_at: NOW },
    evidence_ids: [`declared:${ctx.correlationId}`],
    security_evidence_ids: [],
    confidence: 1,
    first_observed: NOW,
    last_observed: NOW,
    validity: { valid_from: NOW, valid_to: null },
    status: "asserted",
    lock: { locked: false },
    created_at: NOW,
    updated_at: NOW,
  };
  edgeStore.set(id, edge);
  send(ctx, 201, { edge, created: true });
}

function historyAgentEntity() {
  return {
    id: REG_HISTORY_AGENT,
    entity_type: "agent",
    domain_id: REG_DOMAIN,
    display_name: "History agent",
    version: CURRENT_VERSION,
    etag: "etag-history-agent-4",
    lifecycle_status: "active",
    updated_at: NOW,
  };
}

// ---- Item 6: undeclared agents and completeness. Shapes follow catalog/undeclared/models.py.
export const REG_UNDECLARED_ALPHA = `${PREFIX}agent:undeclared-alpha`;
export const REG_UNDECLARED_BETA = `${PREFIX}agent:undeclared-beta`;

const UNDECLARED_ROWS = [
  {
    entity_id: REG_UNDECLARED_ALPHA,
    display_name: "Undeclared alpha",
    domain_id: REG_DOMAIN,
    discovery_rule: "foundry-agent-trace",
    first_seen: "2026-11-01T08:00:00Z",
    last_seen: "2026-11-29T17:30:00Z",
    etag: "etag-undeclared-alpha-1",
    version: 1,
  },
  {
    entity_id: REG_UNDECLARED_BETA,
    display_name: "Undeclared beta",
    domain_id: REG_DOMAIN,
    discovery_rule: null,
    first_seen: null,
    last_seen: null,
    etag: "etag-undeclared-beta-1",
    version: 1,
  },
] as const;

function undeclaredEntity(id: string) {
  const row = UNDECLARED_ROWS.find((r) => r.entity_id === id);
  if (row === undefined) return undefined;
  return {
    id: row.entity_id,
    entity_type: "agent",
    domain_id: row.domain_id,
    display_name: row.display_name,
    version: row.version,
    etag: row.etag,
    lifecycle_status: "draft",
    updated_at: NOW,
  };
}

const BASIS = {
  owner: "The agent has at least one owned_by edge that is in force (not ended).",
  version_label:
    "The agent has at least one AgentVersion linked by agent_id with a non-null semver. The Agent entity itself carries no version field.",
  capability_tags: "The agent declares at least one capability.",
  all_three: "The agent satisfies the owner, version label and capability tags metrics.",
} as const;

function metric(basis: string, count: number, total: number) {
  return {
    status: "available",
    count,
    ratio: Math.round((count / total) * 10000) / 10000,
    basis,
    reason: null,
  };
}

function completenessBody() {
  const total = 8;
  const allThree = metric(BASIS.all_three, 4, total);
  return {
    total,
    metrics: {
      owner: metric(BASIS.owner, 6, total),
      version_label: metric(BASIS.version_label, 5, total),
      capability_tags: metric(BASIS.capability_tags, 7, total),
      all_three: allThree,
    },
    // Top-level mirror of all_three.ratio: PRP-72's find-an-agent tile reads it.
    ratio: allThree.ratio,
    truncated: false,
    scanned: total,
    max_scan_pages: 20,
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const method = ctx.req.method ?? "GET";
  const route =
    /^\/api\/v1\/catalog\/(versions\/diff|versions|edge-assertions|undeclared-agents|completeness)$/.exec(
      url.pathname,
    )?.[1];
  const entity = /^\/api\/v1\/catalog\/entities\/([^/]+)$/.exec(url.pathname);
  const entityId = entity === null ? "" : decodeURIComponent(entity[1] ?? "");
  const isFixtureEntity =
    method === "GET" &&
    (entityId === REG_HISTORY_AGENT ||
      entityId === REG_NO_HISTORY_AGENT ||
      undeclaredEntity(entityId) !== undefined);
  // PRP-76 item 7: registering an undeclared draft saves it with PUT (the form's update path).
  // The shared catalog mock does not hold these fixtures, so this module answers that one write:
  // the saved body comes back one version newer and `active`. The list stays static so specs sharing this server never depend on each other.
  const save = /^\/api\/v1\/catalog\/domains\/[^/]+\/entities\/([^/]+)$/.exec(url.pathname);
  const savedId = save === null ? "" : decodeURIComponent(save[1] ?? "");
  const isFixtureSave = method === "PUT" && undeclaredEntity(savedId) !== undefined;
  if (route === undefined && !isFixtureEntity && !isFixtureSave) return false;
  if (!ctx.authorized) {
    ctx.problem(401, "unauthorized", undefined, "Missing or unrecognised token.");
    return true;
  }
  if (!ctx.readableDomains.includes(REG_DOMAIN)) {
    ctx.forbidden();
    return true;
  }
  if (isFixtureEntity) {
    send(ctx, 200, undeclaredEntity(entityId) ?? { ...historyAgentEntity(), id: entityId });
    return true;
  }
  if (isFixtureSave) {
    if (ctx.role !== "steward") {
      ctx.forbidden();
      return true;
    }
    void ctx.readBody().then((raw) => {
      let body: Record<string, unknown>;
      try {
        body = JSON.parse(raw) as Record<string, unknown>;
      } catch {
        ctx.problem(422, "invalid_schema", undefined, "The body is not valid JSON.");
        return;
      }
      send(ctx, 200, {
        ...body,
        id: savedId,
        version: 2,
        etag: `etag-${savedId}-2`,
        lifecycle_status: "active",
        updated_at: NOW,
      });
    });
    return true;
  }
  if (route === "undeclared-agents" && method === "GET") {
    send(ctx, 200, {
      items: UNDECLARED_ROWS,
      total: UNDECLARED_ROWS.length,
      truncated: false,
      scanned: UNDECLARED_ROWS.length,
      max_scan_pages: 20,
    });
    return true;
  }
  if (route === "completeness" && method === "GET") {
    send(ctx, 200, completenessBody());
    return true;
  }
  if (route === "versions" && method === "GET") listVersions(ctx, url);
  else if (route === "versions/diff" && method === "GET") diffVersions(ctx, url);
  else if (route === "edge-assertions" && method === "POST") {
    void ctx.readBody().then((raw) => assertEdge(ctx, raw));
  } else ctx.problem(405, "invalid_schema", undefined, "Method not allowed.");
  return true;
};

/** Test hook: forgets asserted edges so a repeated run starts from the seed. */
export function resetCatalogRegistrationMock(): void {
  edgeStore.clear();
}
