import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-106 item 1 mock: the governance policy routes under `/api/v1/governance/policy`, shaped
 * after `services/api/neurosphere_api/governance/policy/{router,models,service,deps}.py` and
 * `neurosphere_core/governance/policy/{actions,exceptions,lifecycle,store}.py` (PRP-105). Every id,
 * number and timestamp is SYNTHETIC and human-readable; no fixture carries interaction content.
 *
 * ERROR-PATH TRIGGERS (code / reason as the real server sends them)
 * - 403 `forbidden`: any route of `GOVPOLICY_DOMAIN_FORBIDDEN`; a write by a role without
 *   `govpolicy.manage` (draft, publish, retire: only steward, domain_steward, admin may) or, for
 *   the exception request, without `action.propose` (only analyst, steward, domain_steward; an
 *   admin does NOT hold it).
 * - 503 `dependency_transient` reason `capability_unavailable`: every domain route of
 *   `GOVPOLICY_DOMAIN_ENGINE_OFF` (engine not enabled in this deployment).
 * - Empty domain `GOVPOLICY_DOMAIN_EMPTY`: lists `items: []`; a single policy or violation is
 *   404 `not_found`.
 * - `PUT .../draft`: no `If-Match` -> 422 `invalid_schema` reason `precondition_required`; an
 *   `If-Match` that is not current -> 409 `stale_version` reason `policy_modified`; a published
 *   policy -> 409 `stale_version` reason `policy_published`; a retired one -> `policy_retired`.
 * - `POST .../policies`: a policy whose latest version is a draft -> 409 `stale_version` reason
 *   `policy_draft_exists`; the id `POLICY_OTHER_CUSTOMER_ID` -> 409 reason `policy_exists`.
 * - Out-of-bounds parameter in a draft body (budget `threshold_percent` outside 1..100,
 *   `required_owner.min_owners` outside 1..10, attestation `max_age_days` outside 1..365, no
 *   rules, more than 32 rules): 422 `invalid_schema` reason `parameter_out_of_bounds`, JSON
 *   pointer in `detail`.
 * - Publish (refusal check runs first, as `check_publishable` does before `publish_diff`): a
 *   version with `mode: enforce` -> 422 `invalid_schema` reason `enforce_requires_mode_change`; a
 *   rule kind without an evaluator (`POLICY_DRAFT_ID`) -> 422 reason `rule_kind_unavailable`;
 *   a version that is not a draft -> 422 reason `policy_not_draft`. `POLICY_DRAFT_READY_ID` ->
 *   201 advisory intent; the same `idempotency_key` replays with 200.
 * - Retire: `POLICY_PII_ID` version 2 -> 201 advisory intent; not published -> 422 reason
 *   `policy_not_published`.
 * - Exception request: `VIOLATION_OPEN_ID` -> 201 with a review item id; a violation that is not
 *   open (`VIOLATION_EXCEPTED_ID`, `VIOLATION_RESOLVED_ID`) and `VIOLATION_REFUSED_ID` (open in
 *   the list; the server's view changed since, a race) -> 409 `stale_version` reason
 *   `violation_not_open`; expiry in the past or beyond `EXCEPTION_MAX_DAYS` -> 422 reason
 *   `invalid_exception_expiry`; missing or malformed code or text -> 422 reason
 *   `invalid_justification`.
 * - Unknown policy or violation id: 404 `not_found`. Any other method on a route: 405.
 */

export const GOVPOLICY_API = "/api/v1/governance/policy";
export const GOVPOLICY_DOMAIN = "commercial:e2e:sandbox:domain:finance";
export const GOVPOLICY_DOMAIN_EMPTY = "commercial:e2e:sandbox:domain:empty";
export const GOVPOLICY_DOMAIN_FORBIDDEN = "commercial:e2e:sandbox:domain:restricted";
/** The governance policy engine is off here: every domain route answers 503. */
export const GOVPOLICY_DOMAIN_ENGINE_OFF = "commercial:e2e:sandbox:domain:engine-off";
/** A policy id another customer already uses (`POST` -> 409 `policy_exists`). */
export const POLICY_OTHER_CUSTOMER_ID = "pol-other-cust-001";

/** Published; two versions whose rules differ by an added, a removed and a changed rule. */
export const POLICY_PII_ID = "pol-pii-001";
/** Draft with a rule kind this UI has no editor for and a kind with no evaluator. */
export const POLICY_DRAFT_ID = "pol-ent-draft-001";
/** Draft that can be published. */
export const POLICY_DRAFT_READY_ID = "pol-owner-draft-001";
export const POLICY_RETIRED_ID = "pol-legacy-001";

export const VIOLATION_OPEN_ID = "viol-open-001";
export const VIOLATION_EXCEPTED_ID = "viol-excepted-001";
export const VIOLATION_RESOLVED_ID = "viol-resolved-001";
/** Subject is an agent version; carries the requested exception. */
export const VIOLATION_AGENT_ID = "viol-agent-001";
/** Open, but the server refuses an exception request for it. */
export const VIOLATION_REFUSED_ID = "viol-refused-001";

export const EXCEPTION_REQUESTED_ID = "exc-requested-001";
export const EXCEPTION_APPROVED_ID = "exc-approved-001";
export const EXCEPTION_MAX_DAYS = 90;

export const BINDING_GATEWAY_ID = "bnd-gateway-001";
export const BINDING_SDK_ID = "bnd-sdk-001";
export const BINDING_BUDGET_ID = "bnd-budget-001";

/** Evidence references of `VIOLATION_OPEN_ID`, one per kind. */
export const EVIDENCE_ENTITY_REF = "commercial:e2e:sandbox:model_deployment:gpt-4-1-eastus";
export const EVIDENCE_RELATION_REF = "commercial:e2e:sandbox:edge:support-bot-uses-gpt-4-1";
export const EVIDENCE_INTERACTION_REF = "int-synth-001";
export const EVIDENCE_AUDIT_REF = "aud-synth-001";
export const EVIDENCE_WINDOW_REF = "win-synth-001";

export const REVIEW_ITEM_REQUESTED_ID = "review-exc-001";
/** Roles holding `govpolicy.manage` (permissions.py): steward is the mock persona name. */
export const MANAGE_ROLES: readonly string[] = ["steward", "domain_steward", "admin"];
/** Roles holding `action.propose`: analyst and steward; admin does not. */
export const PROPOSE_ROLES: readonly string[] = ["analyst", "steward", "domain_steward"];

const CLOUD = "commercial";
const CUSTOMER = "e2e";
const STAMP = "2026-11-10T09:00:00Z";
const PRINCIPAL = `${CLOUD}:${CUSTOMER}:entra:person:p-${"0".repeat(64)}`;
const REVIEWER = `${CLOUD}:${CUSTOMER}:entra:person:p-${"1".repeat(64)}`;
const SUBJECT_MODEL = {
  canonical_id: EVIDENCE_ENTITY_REF,
  entity_type: "model_deployment",
};
const SUBJECT_AGENT = {
  canonical_id: "commercial:e2e:sandbox:agent_version:support-bot-v3",
  entity_type: "agent_version",
};

type Doc = Record<string, unknown>;

// -- Capability table (mirror of neurosphere_core ENFORCEMENT_POINT_CAPABILITIES) ---------------

export const MOCK_POINTS: readonly Doc[] = [
  {
    point: "gateway",
    can_block: true,
    what_it_blocks:
      "Only model traffic through a NeuroSphere-managed APIM gateway in manage mode on NeuroSphere-owned products; Commercial only.",
    owning_prp: "PRP-112",
  },
  {
    point: "tool_call",
    can_block: true,
    what_it_blocks: "NeuroSphere's own copilot tool calls.",
    owning_prp: "PRP-113",
  },
  {
    point: "mcp_server",
    can_block: true,
    what_it_blocks: "Calls to NeuroSphere's MCP server tools.",
    owning_prp: "PRP-113",
  },
  {
    point: "mcp_client",
    can_block: true,
    what_it_blocks: "NeuroSphere's outbound calls to registered external MCP servers.",
    owning_prp: "PRP-113",
  },
  {
    point: "sdk",
    can_block: false,
    what_it_blocks: "Nothing: cooperative guard in the workload, never a boundary.",
    owning_prp: "PRP-114",
  },
  {
    point: "budget",
    can_block: false,
    what_it_blocks: "Nothing automatically: proposes a budget_cap_change action for approval.",
    owning_prp: "PRP-115",
  },
  {
    point: "registration",
    can_block: true,
    what_it_blocks: "Withholds activation of an unapproved AgentVersion inside NeuroSphere only.",
    owning_prp: "PRP-108",
  },
];

const KINDS = [
  "model_allow_list",
  "data_sensitivity_access",
  "residency",
  "budget",
  "required_owner",
  "required_attestation",
  "required_approval",
  "content_rule",
  "registration_required",
];
/** The one rule kind `/status` reports as evaluator-unavailable. */
export const UNAVAILABLE_RULE_KIND = "content_rule";

// -- Policies ------------------------------------------------------------------------------------

function rule(
  ruleId: string,
  kind: string,
  params: Doc,
  appliesTo: Doc = { entity_types: ["agent_version"] },
  severity: string | null = null,
): Doc {
  return { rule_id: ruleId, kind, severity, applies_to: appliesTo, params };
}

const MODEL_RULE_V1 = rule("model-allow", "model_allow_list", {
  allowed_models: [{ model_name: "gpt-4.1", model_version: "2025-04-14" }],
});
const MODEL_RULE_V2 = rule("model-allow", "model_allow_list", {
  allowed_models: [
    { model_name: "gpt-4.1", model_version: "2025-04-14" },
    { model_name: "gpt-4.1-mini", model_version: "2025-04-14" },
  ],
});
const SENSITIVITY_RULE = rule(
  "sensitivity-access",
  "data_sensitivity_access",
  {
    sensitivity_categories: ["pii", "phi"],
    access: "read_or_write",
    allowed_when: "agent_version_approved",
  },
  { entity_types: ["agent_version"] },
  "high",
);
const OWNER_RULE = rule("owner-required", "required_owner", {
  min_owners: 1,
  require_active_owner: true,
});
const ATTESTATION_RULE = rule("attestation-fresh", "required_attestation", {
  attestation_kind: "owner_recertification",
  max_age_days: 90,
});

interface Stored {
  doc: Doc;
  rev: number;
}

function policyDoc(id: string, version: number, status: string, rules: Doc[], over: Doc = {}): Doc {
  return {
    schema_version: "1.0.0",
    policy_id: id,
    policy_version: version,
    previous_version: version > 1 ? version - 1 : null,
    cloud: CLOUD,
    customer_id: CUSTOMER,
    domain_id: GOVPOLICY_DOMAIN,
    display_name: id,
    document_url: null,
    status,
    mode: "audit",
    severity: "high",
    rules,
    content_sha256: `sha256-synthetic-${id}-v${version}`,
    created_by: PRINCIPAL,
    created_at: STAMP,
    published_at: status === "draft" ? null : STAMP,
    published_intent_id: status === "draft" ? null : `intent-synth-${id}-v${version}`,
    published_audit_id: status === "draft" ? null : `aud-synth-${id}-v${version}`,
    ...over,
  };
}

function initialPolicies(): Map<string, Stored[]> {
  return new Map<string, Stored[]>([
    [
      POLICY_PII_ID,
      [
        {
          doc: policyDoc(
            POLICY_PII_ID,
            1,
            "retired",
            [MODEL_RULE_V1, SENSITIVITY_RULE, OWNER_RULE],
            {
              display_name: "PII handling",
            },
          ),
          rev: 1,
        },
        {
          doc: policyDoc(
            POLICY_PII_ID,
            2,
            "published",
            [MODEL_RULE_V2, SENSITIVITY_RULE, ATTESTATION_RULE],
            { display_name: "PII handling" },
          ),
          rev: 1,
        },
      ],
    ],
    [
      POLICY_DRAFT_ID,
      [
        {
          doc: policyDoc(
            POLICY_DRAFT_ID,
            1,
            "draft",
            [
              rule("budget-watch", "budget", {
                budget_record_id: "budget-synth-001",
                threshold_percent: 80,
                on_breach: "alert",
              }),
              // A kind this UI version has no editor for (PRP-110 adds it).
              rule("entitlement-check", "identity_entitlement", {
                entitlement_group: "ent-readers",
              }),
              rule("content-scan", UNAVAILABLE_RULE_KIND, {
                detected_categories: ["email_address"],
                min_count: 1,
              }),
            ],
            { display_name: "Entitlements and content", severity: "medium" },
          ),
          rev: 1,
        },
      ],
    ],
    [
      POLICY_DRAFT_READY_ID,
      [
        {
          doc: policyDoc(
            POLICY_DRAFT_READY_ID,
            1,
            "draft",
            [rule("owner-two", "required_owner", { min_owners: 2, require_active_owner: true })],
            { display_name: "Two owners", severity: "medium" },
          ),
          rev: 1,
        },
      ],
    ],
    [
      POLICY_RETIRED_ID,
      [
        {
          doc: policyDoc(
            POLICY_RETIRED_ID,
            1,
            "retired",
            [
              rule("registration-agents", "registration_required", {
                entity_types: ["agent"],
                grace_period_hours: 24,
              }),
            ],
            { display_name: "Legacy registration", severity: "low" },
          ),
          rev: 1,
        },
      ],
    ],
  ]);
}

// -- Violations, exceptions, bindings ----------------------------------------------------------

function evidence(kind: string, ref: string, at = "2026-11-09T12:00:00Z"): Doc {
  return { evidence_kind: kind, ref, observed_at: at };
}

function violationDoc(id: string, over: Doc): Doc {
  return {
    schema_version: "1.0.0",
    violation_id: id,
    cloud: CLOUD,
    customer_id: CUSTOMER,
    domain_id: GOVPOLICY_DOMAIN,
    policy_id: POLICY_PII_ID,
    policy_version: 2,
    rule_id: "model-allow",
    rule_kind: "model_allow_list",
    severity: "high",
    subject: SUBJECT_MODEL,
    status: "open",
    dedup_key: `dedup-synth-${id}`,
    first_seen_at: "2026-11-05T08:00:00Z",
    last_seen_at: "2026-11-09T12:00:00Z",
    occurrence_count: 4,
    evidence: [evidence("catalog_entity", EVIDENCE_ENTITY_REF)],
    exception_id: null,
    resolution: null,
    correlation_id: `corr-synth-${id}`,
    evaluator_version: "policy-eval-1",
    ...over,
  };
}

function initialViolations(): Doc[] {
  return [
    violationDoc(VIOLATION_OPEN_ID, {
      evidence: [
        evidence("catalog_entity", EVIDENCE_ENTITY_REF),
        evidence("relation", EVIDENCE_RELATION_REF),
        evidence("interaction_record", EVIDENCE_INTERACTION_REF),
        evidence("audit_record", EVIDENCE_AUDIT_REF),
        evidence("aggregate_window", EVIDENCE_WINDOW_REF),
      ],
    }),
    violationDoc(VIOLATION_AGENT_ID, {
      rule_id: "attestation-fresh",
      rule_kind: "required_attestation",
      severity: "medium",
      subject: SUBJECT_AGENT,
      occurrence_count: 1,
      evidence: [evidence("catalog_entity", SUBJECT_AGENT.canonical_id)],
      exception_id: null,
    }),
    violationDoc(VIOLATION_EXCEPTED_ID, {
      rule_id: "sensitivity-access",
      rule_kind: "data_sensitivity_access",
      status: "excepted",
      exception_id: EXCEPTION_APPROVED_ID,
      evidence: [evidence("catalog_entity", EVIDENCE_ENTITY_REF)],
    }),
    violationDoc(VIOLATION_RESOLVED_ID, {
      policy_version: 1,
      rule_id: "owner-required",
      rule_kind: "required_owner",
      severity: "low",
      status: "resolved",
      evidence: [evidence("catalog_entity", EVIDENCE_ENTITY_REF)],
      resolution: {
        resolved_at: "2026-11-08T10:00:00Z",
        reason_code: "subject_remediated",
        intent_id: "intent-synth-001",
        audit_id: "aud-synth-002",
      },
    }),
    violationDoc(VIOLATION_REFUSED_ID, {
      subject: {
        canonical_id: "commercial:e2e:sandbox:model_deployment:gpt-3-5-westus",
        entity_type: "model_deployment",
      },
      evidence: [
        evidence("catalog_entity", "commercial:e2e:sandbox:model_deployment:gpt-3-5-westus"),
      ],
    }),
  ];
}

function exceptionDoc(id: string, over: Doc): Doc {
  return {
    schema_version: "1.0.0",
    exception_id: id,
    cloud: CLOUD,
    customer_id: CUSTOMER,
    domain_id: GOVPOLICY_DOMAIN,
    policy_id: POLICY_PII_ID,
    rule_id: "attestation-fresh",
    subject: SUBJECT_AGENT,
    violation_id: VIOLATION_AGENT_ID,
    status: "requested",
    reason_code: "business_continuity",
    requested_by: PRINCIPAL,
    requested_at: "2026-11-09T09:00:00Z",
    review_item_id: REVIEW_ITEM_REQUESTED_ID,
    decided_by: null,
    decided_at: null,
    expires_at: "2027-01-15T00:00:00Z",
    audit_id: null,
    ...over,
  };
}

function initialExceptions(): Doc[] {
  return [
    exceptionDoc(EXCEPTION_REQUESTED_ID, {}),
    exceptionDoc(EXCEPTION_APPROVED_ID, {
      rule_id: "sensitivity-access",
      subject: SUBJECT_MODEL,
      violation_id: VIOLATION_EXCEPTED_ID,
      status: "approved",
      review_item_id: "review-exc-002",
      decided_by: REVIEWER,
      decided_at: "2026-11-09T15:00:00Z",
      expires_at: "2027-01-31T00:00:00Z",
      audit_id: "aud-synth-003",
    }),
  ];
}

function bindingDoc(id: string, point: string, over: Doc = {}): Doc {
  return {
    schema_version: "1.0.0",
    binding_id: id,
    cloud: CLOUD,
    customer_id: CUSTOMER,
    domain_id: GOVPOLICY_DOMAIN,
    policy_id: POLICY_PII_ID,
    point,
    target: null,
    mode: "audit",
    state: "pending",
    last_intent_id: null,
    last_audit_id: null,
    last_verified_at: null,
    ...over,
  };
}

function bindingDocs(): Doc[] {
  return [
    bindingDoc(BINDING_GATEWAY_ID, "gateway", {
      target: {
        canonical_id: "commercial:e2e:sandbox:apim_product:support-models",
        entity_type: "apim_product",
      },
      state: "applied",
      last_verified_at: "2026-11-09T18:00:00Z",
    }),
    bindingDoc(BINDING_SDK_ID, "sdk"),
    bindingDoc(BINDING_BUDGET_ID, "budget", { policy_id: POLICY_DRAFT_ID, state: "not_supported" }),
  ];
}

// -- State ---------------------------------------------------------------------------------------

interface State {
  policies: Map<string, Stored[]>;
  violations: Doc[];
  exceptions: Doc[];
  replays: Map<string, Doc>;
  counter: number;
}

function initial(): State {
  return {
    policies: initialPolicies(),
    violations: initialViolations(),
    exceptions: initialExceptions(),
    replays: new Map(),
    counter: 0,
  };
}

let state = initial();

export function resetGovernancePolicy(): void {
  state = initial();
}

/** Every fixture document as served, for the no-content test. */
export function governancePolicyFixtures(): unknown[] {
  const fresh = initial();
  return [
    ...[...fresh.policies.values()].flat().map((s) => policyView(s)),
    ...fresh.violations.map(violationView),
    ...fresh.exceptions.map(exceptionView),
    ...bindingDocs().map(bindingView),
    statusView(),
  ];
}

const etagOf = (s: Stored): string =>
  `"etag-${String(s.doc["policy_id"])}-v${String(s.doc["policy_version"])}-r${s.rev}"`;

/** `sha256:` plus 64 digits, as the server's digest shape; synthetic and deterministic. */
function digestOf(doc: Doc): string {
  let n = 0;
  for (const ch of String(doc["content_sha256"])) n = (n * 31 + ch.charCodeAt(0)) % 1_000_000_007;
  return `sha256:${String(n).padStart(64, "0")}`;
}

/** `check_publishable`: `enforce_requires_mode_change` first, then one per unevaluable rule. */
function refusalsOf(doc: Doc): Doc[] {
  const out: Doc[] = [];
  if (doc["mode"] === "enforce")
    out.push({ reason: "enforce_requires_mode_change", pointer: "/mode" });
  const rules = (doc["rules"] ?? []) as Doc[];
  rules.forEach((r, i) => {
    const kind = String(r["kind"]);
    if (!KINDS.includes(kind) || kind === UNAVAILABLE_RULE_KIND) {
      out.push({ reason: "rule_kind_unavailable", pointer: `/rules/${i}/kind` });
    }
  });
  return out;
}

function policyView(s: Stored): Doc {
  return {
    policy: s.doc,
    etag: etagOf(s),
    policy_digest: digestOf(s.doc),
    publish_refusals: s.doc["status"] === "draft" ? refusalsOf(s.doc) : [],
  };
}

const violationView = (doc: Doc): Doc => ({
  violation: doc,
  etag: `"etag-${String(doc["violation_id"])}"`,
});

const exceptionView = (doc: Doc): Doc => ({
  exception: doc,
  etag: `"etag-${String(doc["exception_id"])}"`,
});

function bindingView(doc: Doc): Doc {
  return {
    binding: doc,
    etag: `"etag-${String(doc["binding_id"])}"`,
    version: 1,
    retired: false,
    capability: MOCK_POINTS.find((p) => p["point"] === doc["point"]) ?? null,
  };
}

function statusView(): Doc {
  return {
    rule_kinds: KINDS.map((kind) =>
      kind === UNAVAILABLE_RULE_KIND
        ? { kind, status: "evaluator_unavailable", reason: "content_capture_not_enabled" }
        : { kind, status: "available", reason: null },
    ),
    runs: [
      {
        domain_id: GOVPOLICY_DOMAIN,
        status: {
          run_id: "run-synth-001",
          state: "completed",
          started_at: "2026-11-09T12:00:00Z",
          finished_at: "2026-11-09T12:00:05Z",
          policies_evaluated: 3,
          violations_opened: 4,
        },
      },
      { domain_id: GOVPOLICY_DOMAIN_EMPTY, status: null },
    ],
    runs_truncated: false,
    points: MOCK_POINTS,
  };
}

// -- HTTP helpers --------------------------------------------------------------------------------

function json(
  ctx: FeatureMockContext,
  status: number,
  body: unknown,
  extra: Record<string, string> = {},
  type = "application/json",
): void {
  ctx.res.writeHead(status, { "content-type": type, ...ctx.cors, ...extra });
  ctx.res.end(JSON.stringify(body));
}

function problem(
  ctx: FeatureMockContext,
  status: number,
  code: string,
  reason: string,
  detail: string = reason,
): void {
  json(
    ctx,
    status,
    {
      schema_version: "1.0.0",
      type: `https://neurosphere.invalid/problems/${code.replaceAll("_", "-")}`,
      title: code.replaceAll("_", " "),
      status,
      detail,
      instance: ctx.url.pathname,
      code,
      reason,
      retryable: false,
      correlation_id: ctx.correlationId,
    },
    {},
    "application/problem+json",
  );
}

async function readJson(ctx: FeatureMockContext): Promise<Doc> {
  try {
    const parsed: unknown = JSON.parse(await ctx.readBody());
    return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)
      ? (parsed as Doc)
      : {};
  } catch {
    return {};
  }
}

function page<T>(ctx: FeatureMockContext, all: T[]): { items: T[]; next_cursor: string | null } {
  const limit = Math.min(100, Number(ctx.url.searchParams.get("limit") ?? 25) || 25);
  const start = Number(ctx.url.searchParams.get("cursor")?.replace(/^page-/, "") ?? 0) || 0;
  const items = all.slice(start, start + limit);
  return { items, next_cursor: start + limit < all.length ? `page-${start + limit}` : null };
}

const latest = (versions: Stored[]): Stored => versions[versions.length - 1] as Stored;

// -- Draft validation ----------------------------------------------------------------------------

/** The first out-of-bounds parameter (JSON pointer), or undefined when the body is acceptable. */
function outOfBounds(body: Doc): string | undefined {
  const rules = body["rules"];
  if (!Array.isArray(rules) || rules.length < 1 || rules.length > 32) return "/rules";
  for (const [index, entry] of rules.entries()) {
    const r = entry as Doc;
    const params = (r["params"] ?? {}) as Doc;
    const bad = (key: string, lo: number, hi: number): boolean => {
      const value = params[key];
      return typeof value !== "number" || value < lo || value > hi;
    };
    const at = (key: string): string => `/rules/${index}/params/${key}`;
    if (r["kind"] === "budget" && bad("threshold_percent", 1, 100)) return at("threshold_percent");
    if (r["kind"] === "required_owner" && "min_owners" in params && bad("min_owners", 1, 10)) {
      return at("min_owners");
    }
    if (r["kind"] === "required_attestation" && bad("max_age_days", 1, 365)) {
      return at("max_age_days");
    }
  }
  return undefined;
}

function nextDraftDoc(current: Doc, body: Doc, over: Doc = {}): Doc {
  return {
    ...current,
    display_name: body["display_name"],
    document_url: body["document_url"] ?? null,
    mode: body["mode"] ?? "audit",
    severity: body["severity"],
    rules: body["rules"],
    content_sha256: `sha256-synthetic-${String(current["policy_id"])}-edit-${state.counter}`,
    ...over,
  };
}

// -- Route handlers ------------------------------------------------------------------------------

function stageIntent(policy: Doc, stage: "publish" | "retire", body: Doc): Doc {
  state.counter += 1;
  const id = String(policy["policy_id"]);
  const version = Number(policy["policy_version"]);
  const intent = {
    schema_version: "1.0",
    intent_id: `intent-gp-${stage}-${state.counter}`,
    action_kind: "governance_policy_publish",
    actor: { principal_pseudonym: "p-maker", principal_kind: "user", on_behalf_of: null },
    target: {
      canonical_id: `${CLOUD}:${CUSTOMER}:neurosphere:governance_policy:${id}`,
      entity_type: "governance_policy",
    },
    target_version: `v${version}`,
    proposed_diff: {
      format: "json_patch",
      operations: [
        { op: "test", path: "/policy_version", value: version },
        { op: "test", path: "/policy_digest", value: digestOf(policy) },
        { op: "replace", path: "/status", value: stage === "publish" ? "published" : "retired" },
      ],
    },
    prerequisite_results: [],
    evidence: [],
    confirmation_hash: null,
    confirmation_expires_at: null,
    idempotency_key: body["idempotency_key"],
    channel: body["channel"] ?? "rest",
    state: "validated",
    status_reason: "advisory_connector: the write connector is advisory; nothing can execute",
    dry_run: false,
    correlation_id: `corr-synth-gp-${state.counter}`,
    created_at: STAMP,
    state_changed_at: STAMP,
  };
  return {
    intent,
    advisory: true,
    requires_approval: true,
    self_approval_forbidden: false,
    review_item_id: null,
    execution: null,
  };
}

function stage(
  ctx: FeatureMockContext,
  versions: Stored[],
  which: "publish" | "retire",
  body: Doc,
): void {
  const key = String(body["idempotency_key"] ?? "");
  const replay = state.replays.get(key);
  if (replay !== undefined) return json(ctx, 200, replay);
  const wanted = Number(body["version"]);
  const target = versions.find((s) => s.doc["policy_version"] === wanted);
  if (target === undefined || !/^[A-Za-z0-9._:-]{16,128}$/.test(key)) {
    return problem(ctx, 422, "invalid_schema", "invalid_stage_body");
  }
  if (which === "publish") {
    // check_publishable runs before publish_diff checks the state.
    const [first] = refusalsOf(target.doc);
    if (first !== undefined) {
      return problem(
        ctx,
        422,
        "invalid_schema",
        String(first["reason"]),
        "This version cannot be published in this deployment.",
      );
    }
    if (target.doc["status"] !== "draft") {
      return problem(ctx, 422, "invalid_schema", "policy_not_draft");
    }
  } else if (target.doc["status"] !== "published") {
    return problem(ctx, 422, "invalid_schema", "policy_not_published");
  }
  const view = stageIntent(target.doc, which, body);
  state.replays.set(key, view);
  json(ctx, 201, view);
}

async function policyRoutes(
  ctx: FeatureMockContext,
  rest: string[],
  method: string,
  domain: string,
): Promise<void> {
  const [policyId, tail] = rest;
  if (policyId === undefined) {
    if (method === "GET") {
      const all = domain === GOVPOLICY_DOMAIN ? [...state.policies.values()].map(latest) : [];
      const { items, next_cursor } = page(ctx, all.map(policyView));
      return json(ctx, 200, { items, next_cursor });
    }
    if (method !== "POST") return problem(ctx, 405, "invalid_schema", "method_not_allowed");
    const body = await readJson(ctx);
    const id = String(body["policy_id"] ?? "");
    if (!/^[a-z0-9][a-z0-9._-]{0,63}$/.test(id)) {
      return problem(ctx, 422, "invalid_schema", "invalid_policy_id");
    }
    const bad = outOfBounds(body);
    if (bad !== undefined) {
      return problem(
        ctx,
        422,
        "invalid_schema",
        "parameter_out_of_bounds",
        `Out of bounds: ${bad}`,
      );
    }
    if (id === POLICY_OTHER_CUSTOMER_ID) {
      return problem(ctx, 409, "stale_version", "policy_exists", "policy id is already used");
    }
    const existing = state.policies.get(id);
    if (existing !== undefined && latest(existing).doc["status"] === "draft") {
      return problem(ctx, 409, "stale_version", "policy_draft_exists");
    }
    state.counter += 1;
    const version = existing === undefined ? 1 : Number(latest(existing).doc["policy_version"]) + 1;
    const doc = nextDraftDoc(policyDoc(id, version, "draft", []), body);
    const created: Stored = { doc, rev: 1 };
    state.policies.set(id, [...(existing ?? []), created]);
    return json(ctx, 201, policyView(created), { etag: etagOf(created) });
  }
  const versions = state.policies.get(policyId);
  if (domain !== GOVPOLICY_DOMAIN || versions === undefined) {
    return problem(ctx, 404, "not_found", "policy_not_found");
  }
  if (tail === undefined && method === "GET") {
    const wanted = ctx.url.searchParams.get("version");
    const found =
      wanted === null
        ? latest(versions)
        : versions.find((s) => String(s.doc["policy_version"]) === wanted);
    if (found === undefined) return problem(ctx, 404, "not_found", "version_not_found");
    return json(ctx, 200, policyView(found), { etag: etagOf(found) });
  }
  if (tail === "versions" && method === "GET") {
    return json(ctx, 200, { items: versions.map(policyView) });
  }
  if (tail === "draft" && method === "PUT") {
    const body = await readJson(ctx);
    const current = latest(versions);
    const header = ctx.req.headers["if-match"];
    if (header === undefined) {
      return problem(ctx, 422, "invalid_schema", "precondition_required", "If-Match is required");
    }
    if (current.doc["status"] === "published") {
      return problem(ctx, 409, "stale_version", "policy_published");
    }
    if (current.doc["status"] !== "draft") {
      return problem(ctx, 409, "stale_version", "policy_retired");
    }
    if (header !== etagOf(current)) return problem(ctx, 409, "stale_version", "policy_modified");
    const bad = outOfBounds(body);
    if (bad !== undefined) {
      return problem(
        ctx,
        422,
        "invalid_schema",
        "parameter_out_of_bounds",
        `Out of bounds: ${bad}`,
      );
    }
    state.counter += 1;
    current.doc = nextDraftDoc(current.doc, body);
    current.rev += 1;
    return json(ctx, 200, policyView(current), { etag: etagOf(current) });
  }
  if ((tail === "publish" || tail === "retire") && method === "POST") {
    return stage(ctx, versions, tail, await readJson(ctx));
  }
  problem(ctx, 405, "invalid_schema", "method_not_allowed");
}

async function exceptionRequest(ctx: FeatureMockContext, violation: Doc): Promise<void> {
  const body = await readJson(ctx);
  const violationId = String(violation["violation_id"]);
  if (violationId === VIOLATION_REFUSED_ID || violation["status"] !== "open") {
    return problem(
      ctx,
      409,
      "stale_version",
      "violation_not_open",
      "The violation is no longer open.",
    );
  }
  const code = body["justification_code"];
  const text = body["justification_text"];
  if (typeof code !== "string" || !/^[a-z][a-z0-9_]{0,63}$/.test(code)) {
    return problem(ctx, 422, "invalid_schema", "invalid_justification");
  }
  if (typeof text !== "string" || text.length < 1 || text.length > 1000) {
    return problem(ctx, 422, "invalid_schema", "invalid_justification");
  }
  const expires = Date.parse(String(body["expires_at"] ?? ""));
  const now = Date.now();
  if (Number.isNaN(expires) || expires <= now || expires > now + EXCEPTION_MAX_DAYS * 86_400_000) {
    return problem(
      ctx,
      422,
      "invalid_schema",
      "invalid_exception_expiry",
      `The expiry must be in the future and at most ${EXCEPTION_MAX_DAYS} days away.`,
    );
  }
  state.counter += 1;
  const reviewItemId = `review-exc-new-${state.counter}`;
  const doc = exceptionDoc(`exc-new-${state.counter}`, {
    rule_id: violation["rule_id"],
    policy_id: violation["policy_id"],
    subject: violation["subject"],
    violation_id: violationId,
    reason_code: code,
    requested_at: new Date(now).toISOString().replace(/\.\d{3}Z$/, "Z"),
    review_item_id: reviewItemId,
    expires_at: new Date(expires).toISOString().replace(/\.\d{3}Z$/, "Z"),
  });
  state.exceptions = [...state.exceptions, doc];
  json(ctx, 201, { ...exceptionView(doc), review_item_id: reviewItemId });
}

async function route(ctx: FeatureMockContext, parts: string[]): Promise<void> {
  const method = ctx.req.method ?? "GET";
  if (parts[0] === "status") {
    if (method !== "GET") return problem(ctx, 405, "invalid_schema", "method_not_allowed");
    return json(ctx, 200, statusView());
  }
  const [, rawDomain = "", kind = "", ...rest] = parts;
  const domain = decodeURIComponent(rawDomain);
  if (domain === GOVPOLICY_DOMAIN_FORBIDDEN) {
    return problem(ctx, 403, "forbidden", "forbidden", "You may not read this domain.");
  }
  if (domain === GOVPOLICY_DOMAIN_ENGINE_OFF) {
    return problem(
      ctx,
      503,
      "dependency_transient",
      "capability_unavailable",
      "The governance policy engine is not enabled in this deployment.",
    );
  }
  if (method !== "GET") {
    const proposing = kind === "violations";
    const allowed = proposing ? PROPOSE_ROLES : MANAGE_ROLES;
    if (ctx.role === undefined || !allowed.includes(ctx.role)) {
      return problem(ctx, 403, "forbidden", "forbidden", "Your role may not do this.");
    }
  }
  const inDomain = domain === GOVPOLICY_DOMAIN;
  if (kind === "policies") return policyRoutes(ctx, rest, method, domain);
  if (kind === "violations") {
    const [violationId, tail] = rest;
    if (violationId === undefined && method === "GET") {
      const q = ctx.url.searchParams;
      const all = (inDomain ? state.violations : []).filter(
        (v) =>
          (q.get("status") === null || v["status"] === q.get("status")) &&
          (q.get("severity") === null || v["severity"] === q.get("severity")) &&
          (q.get("policy_id") === null || v["policy_id"] === q.get("policy_id")) &&
          (q.get("rule_id") === null || v["rule_id"] === q.get("rule_id")),
      );
      return json(ctx, 200, page(ctx, all.map(violationView)));
    }
    const found = state.violations.find((v) => v["violation_id"] === violationId);
    if (violationId !== undefined && (!inDomain || found === undefined)) {
      return problem(ctx, 404, "not_found", "violation_not_found");
    }
    if (found !== undefined && tail === undefined && method === "GET") {
      return json(ctx, 200, violationView(found));
    }
    if (found !== undefined && tail === "exception-requests" && method === "POST") {
      return exceptionRequest(ctx, found);
    }
  }
  if (kind === "exceptions" && rest.length === 0 && method === "GET") {
    const q = ctx.url.searchParams;
    const all = (inDomain ? state.exceptions : []).filter(
      (e) =>
        (q.get("status") === null || e["status"] === q.get("status")) &&
        (q.get("policy_id") === null || e["policy_id"] === q.get("policy_id")) &&
        (q.get("violation_id") === null || e["violation_id"] === q.get("violation_id")),
    );
    return json(ctx, 200, page(ctx, all.map(exceptionView)));
  }
  if (kind === "bindings" && rest.length === 0 && method === "GET") {
    const q = ctx.url.searchParams;
    const all = (inDomain ? bindingDocs() : []).filter(
      (b) =>
        (q.get("policy_id") === null || b["policy_id"] === q.get("policy_id")) &&
        (q.get("point") === null || b["point"] === q.get("point")),
    );
    return json(ctx, 200, { items: all.map(bindingView) });
  }
  problem(ctx, 405, "invalid_schema", "method_not_allowed");
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  if (url.pathname !== GOVPOLICY_API && !url.pathname.startsWith(`${GOVPOLICY_API}/`)) {
    return false;
  }
  if (!ctx.authorized) {
    json(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const parts = url.pathname
    .slice(GOVPOLICY_API.length)
    .split("/")
    .filter((p) => p !== "");
  void route(ctx, parts);
  return true;
};
