import { beforeEach, describe, expect, it } from "vitest";
import {
  POINT_CAPABILITIES,
  tableFromViews,
} from "../../../src/features/governance/policy/capabilities";
import type { PointCapabilityView } from "../../../src/features/governance/policy/types";
import type { FeatureMockContext } from "./context.ts";
import {
  BINDING_GATEWAY_ID,
  EVIDENCE_AUDIT_REF,
  EVIDENCE_ENTITY_REF,
  EVIDENCE_INTERACTION_REF,
  EVIDENCE_RELATION_REF,
  EXCEPTION_APPROVED_ID,
  EXCEPTION_REQUESTED_ID,
  GOVPOLICY_API,
  GOVPOLICY_DOMAIN,
  GOVPOLICY_DOMAIN_EMPTY,
  GOVPOLICY_DOMAIN_ENGINE_OFF,
  GOVPOLICY_DOMAIN_FORBIDDEN,
  POLICY_OTHER_CUSTOMER_ID,
  MOCK_POINTS,
  POLICY_DRAFT_ID,
  POLICY_DRAFT_READY_ID,
  POLICY_PII_ID,
  POLICY_RETIRED_ID,
  UNAVAILABLE_RULE_KIND,
  VIOLATION_AGENT_ID,
  VIOLATION_EXCEPTED_ID,
  VIOLATION_OPEN_ID,
  VIOLATION_REFUSED_ID,
  VIOLATION_RESOLVED_ID,
  governancePolicyFixtures,
  handle,
  resetGovernancePolicy,
} from "./governance-policy.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Body = Record<string, any>;

interface Reply {
  readonly handled: boolean;
  readonly status: number;
  readonly headers: Record<string, string>;
  readonly body: Body;
}

async function call(
  method: string,
  pathAndQuery: string,
  opts: { role?: string | undefined; body?: unknown; ifMatch?: string; authorized?: boolean } = {},
): Promise<Reply> {
  let status = 0;
  let headers: Record<string, string> = {};
  let text = "";
  let done: () => void = () => undefined;
  const finished = new Promise<void>((resolve) => {
    done = resolve;
  });
  const ctx = {
    req: { method, headers: opts.ifMatch === undefined ? {} : { "if-match": opts.ifMatch } },
    res: {
      writeHead: (s: number, h: Record<string, string>) => {
        status = s;
        headers = h;
      },
      end: (t?: string) => {
        text = t ?? "";
        done();
      },
    },
    url: new URL(`http://mock${pathAndQuery}`),
    cors: {},
    readBody: () => Promise.resolve(opts.body === undefined ? "" : JSON.stringify(opts.body)),
    authorized: opts.authorized ?? true,
    role: "role" in opts ? opts.role : "admin",
    correlationId: "corr-test",
  } as unknown as FeatureMockContext;
  const handled = handle(ctx);
  if (handled) await finished;
  const parse = (): Body => {
    try {
      return JSON.parse(text) as Body;
    } catch {
      return {};
    }
  };
  return { handled, status, headers, body: parse() };
}

const D = encodeURIComponent(GOVPOLICY_DOMAIN);
const base = `${GOVPOLICY_API}/domains/${D}`;
const stageBody = (version: number, key = ["idem", "key", "0123456789"].join("-")) => ({
  version,
  idempotency_key: key,
  channel: "button",
});

function isoInDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString();
}

beforeEach(resetGovernancePolicy);

describe("governance policy mock: routing", () => {
  it("passes on anything outside its prefix and on an empty context", async () => {
    expect((await call("GET", "/api/v1/catalog/entities")).handled).toBe(false);
    expect(handle({} as unknown as FeatureMockContext)).toBe(false);
  });

  it("answers 401 without a token", async () => {
    const r = await call("GET", `${base}/policies`, { authorized: false });
    expect(r.status).toBe(401);
  });
});

describe("governance policy mock: policies", () => {
  it("lists the latest version of each policy: draft, published and retired", async () => {
    const r = await call("GET", `${base}/policies`);
    expect(r.status).toBe(200);
    const byId = Object.fromEntries(
      r.body["items"].map((v: Body) => [v["policy"]["policy_id"], v["policy"]]),
    );
    expect(byId[POLICY_PII_ID]).toMatchObject({ status: "published", policy_version: 2 });
    expect(byId[POLICY_DRAFT_ID]["status"]).toBe("draft");
    expect(byId[POLICY_DRAFT_READY_ID]["status"]).toBe("draft");
    expect(byId[POLICY_RETIRED_ID]["status"]).toBe("retired");
    expect(r.body["next_cursor"]).toBeNull();
  });

  it("pages with the server cursor", async () => {
    const first = await call("GET", `${base}/policies?limit=3`);
    expect(first.body["items"]).toHaveLength(3);
    expect(first.body["next_cursor"]).toBe("page-3");
    const second = await call("GET", `${base}/policies?limit=3&cursor=page-3`);
    expect(second.body["items"]).toHaveLength(1);
    expect(second.body["next_cursor"]).toBeNull();
  });

  it("serves two versions of the published policy that differ by an added, a removed and a changed rule", async () => {
    const r = await call("GET", `${base}/policies/${POLICY_PII_ID}/versions`);
    const [v1, v2] = r.body["items"].map((v: Body) => v["policy"]);
    const ids = (p: Body): string[] => p["rules"].map((x: Body) => x["rule_id"]);
    expect(ids(v1)).toContain("owner-required");
    expect(ids(v2)).not.toContain("owner-required");
    expect(ids(v2)).toContain("attestation-fresh");
    expect(ids(v1)).not.toContain("attestation-fresh");
    const model = (p: Body): Body => p["rules"].find((x: Body) => x["rule_id"] === "model-allow");
    expect(model(v1)["params"]).not.toEqual(model(v2)["params"]);
  });

  it("returns the requested version and the ETag header", async () => {
    const r = await call("GET", `${base}/policies/${POLICY_PII_ID}?version=1`);
    expect(r.body["policy"]["policy_version"]).toBe(1);
    expect(r.headers["etag"]).toBe(r.body["etag"]);
    expect((await call("GET", `${base}/policies/${POLICY_PII_ID}?version=9`)).status).toBe(404);
  });

  it("carries a rule kind the UI does not know and a publish refusal on the draft", async () => {
    const r = await call("GET", `${base}/policies/${POLICY_DRAFT_ID}`);
    const kinds = r.body["policy"]["rules"].map((x: Body) => x["kind"]);
    expect(kinds).toContain("identity_entitlement");
    expect(r.body["publish_refusals"]).toEqual([
      { reason: "rule_kind_unavailable", pointer: "/rules/1/kind" },
      { reason: "rule_kind_unavailable", pointer: "/rules/2/kind" },
    ]);
  });

  it("is 404 for an unknown policy and for every policy of the empty domain", async () => {
    expect((await call("GET", `${base}/policies/pol-nope-001`)).status).toBe(404);
    const empty = encodeURIComponent(GOVPOLICY_DOMAIN_EMPTY);
    const list = await call("GET", `${GOVPOLICY_API}/domains/${empty}/policies`);
    expect(list.body["items"]).toEqual([]);
    const one = await call("GET", `${GOVPOLICY_API}/domains/${empty}/policies/${POLICY_PII_ID}`);
    expect(one.status).toBe(404);
  });
});

describe("governance policy mock: draft writes", () => {
  const body = {
    display_name: "Two owners",
    mode: "audit",
    severity: "medium",
    rules: [
      {
        rule_id: "owner-two",
        kind: "required_owner",
        applies_to: {},
        params: { min_owners: 3, require_active_owner: true },
      },
    ],
  };

  it("creates a draft with 201 and an ETag", async () => {
    const r = await call("POST", `${base}/policies`, {
      body: { ...body, policy_id: "pol-new-001" },
    });
    expect(r.status).toBe(201);
    expect(r.headers["etag"]).toBe(r.body["etag"]);
    expect(r.body["policy"]).toMatchObject({ policy_id: "pol-new-001", status: "draft" });
    expect((await call("GET", `${base}/policies/pol-new-001`)).status).toBe(200);
  });

  it("saves under If-Match and rotates the ETag", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}`;
    const loaded = await call("GET", path);
    const saved = await call("PUT", `${path}/draft`, { body, ifMatch: loaded.body["etag"] });
    expect(saved.status).toBe(200);
    expect(saved.body["etag"]).not.toBe(loaded.body["etag"]);
    expect(saved.body["policy"]["rules"][0]["params"]["min_owners"]).toBe(3);
  });

  it("is 409 stale_version on a stale If-Match and never overwrites", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}`;
    const loaded = await call("GET", path);
    const stale = await call("PUT", `${path}/draft`, { body, ifMatch: '"etag-old"' });
    expect(stale.status).toBe(409);
    expect(stale.body).toMatchObject({ code: "stale_version", reason: "policy_modified" });
    expect((await call("GET", path)).body["etag"]).toBe(loaded.body["etag"]);
  });

  it("is 422 precondition_required without If-Match", async () => {
    const r = await call("PUT", `${base}/policies/${POLICY_DRAFT_READY_ID}/draft`, { body });
    expect(r.status).toBe(422);
    expect(r.body).toMatchObject({ code: "invalid_schema", reason: "precondition_required" });
  });

  it("refuses a save over a published policy", async () => {
    const path = `${base}/policies/${POLICY_PII_ID}`;
    const loaded = await call("GET", path);
    const r = await call("PUT", `${path}/draft`, { body, ifMatch: loaded.body["etag"] });
    expect(r.body).toMatchObject({ code: "stale_version", reason: "policy_published" });
  });

  it("is 422 invalid_schema with a reason for an out-of-bounds parameter", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}`;
    const loaded = await call("GET", path);
    const bad = {
      ...body,
      rules: [{ rule_id: "b", kind: "budget", params: { threshold_percent: 1001 } }],
    };
    const r = await call("PUT", `${path}/draft`, { body: bad, ifMatch: loaded.body["etag"] });
    expect(r.status).toBe(422);
    expect(r.body).toMatchObject({ code: "invalid_schema", reason: "parameter_out_of_bounds" });
    expect(r.body["detail"]).toContain("/rules/0/params/threshold_percent");
  });

  it("accepts parameters at the schema maxima (policy-definition.schema.json)", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}`;
    const loaded = await call("GET", path);
    const atMax = {
      ...body,
      rules: [
        { rule_id: "b", kind: "budget", params: { threshold_percent: 1000 } },
        { rule_id: "o", kind: "required_owner", params: { min_owners: 5 } },
        { rule_id: "a", kind: "required_attestation", params: { max_age_days: 730 } },
      ],
    };
    const r = await call("PUT", `${path}/draft`, { body: atMax, ifMatch: loaded.body["etag"] });
    expect(r.body["reason"]).not.toBe("parameter_out_of_bounds");
  });
});

describe("governance policy mock: publish and retire", () => {
  it("drafts an advisory governance_policy_publish intent with the server's reason", async () => {
    const r = await call("POST", `${base}/policies/${POLICY_DRAFT_READY_ID}/publish`, {
      body: stageBody(1),
    });
    expect(r.status).toBe(201);
    expect(r.body["advisory"]).toBe(true);
    expect(r.body["intent"]).toMatchObject({
      action_kind: "governance_policy_publish",
      state: "validated",
      target_version: `v1`,
    });
    expect(r.body["intent"]["status_reason"]).toContain("advisory_connector");
    // The server's three ops, in order: version (an int), digest, status.
    const ops: Body[] = r.body["intent"]["proposed_diff"]["operations"];
    expect(ops.map((o) => [o["op"], o["path"]])).toEqual([
      ["test", "/policy_version"],
      ["test", "/policy_digest"],
      ["replace", "/status"],
    ]);
    expect(ops[0]?.["value"]).toBe(1);
    expect(ops[1]?.["value"]).toMatch(/^sha256:[0-9]{64}$/);
    expect(ops[1]?.["value"]).toBe(
      (await call("GET", `${base}/policies/${POLICY_DRAFT_READY_ID}`)).body["policy_digest"],
    );
    expect(ops[2]?.["value"]).toBe("published");
    // The policy keeps showing draft until the server says otherwise.
    const after = await call("GET", `${base}/policies/${POLICY_DRAFT_READY_ID}`);
    expect(after.body["policy"]["status"]).toBe("draft");
  });

  it("replays the same idempotency key with 200", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}/publish`;
    const first = await call("POST", path, { body: stageBody(1) });
    const again = await call("POST", path, { body: stageBody(1) });
    expect(again.status).toBe(200);
    expect(again.body["intent"]["intent_id"]).toBe(first.body["intent"]["intent_id"]);
  });

  it("refuses to publish a draft with an unavailable rule kind", async () => {
    const r = await call("POST", `${base}/policies/${POLICY_DRAFT_ID}/publish`, {
      body: stageBody(1),
    });
    expect(r.status).toBe(422);
    expect(r.body).toMatchObject({ code: "invalid_schema", reason: "rule_kind_unavailable" });
  });

  it("refuses publishing a version with mode enforce, before any state check", async () => {
    const path = `${base}/policies/${POLICY_DRAFT_READY_ID}`;
    const loaded = await call("GET", path);
    const body = {
      display_name: "Two owners",
      mode: "enforce",
      severity: "medium",
      rules: loaded.body["policy"]["rules"],
    };
    await call("PUT", `${path}/draft`, { body, ifMatch: loaded.body["etag"] });
    const r = await call("POST", `${path}/publish`, { body: stageBody(1) });
    expect(r.status).toBe(422);
    expect(r.body).toMatchObject({
      code: "invalid_schema",
      reason: "enforce_requires_mode_change",
    });
  });

  it("is 422 policy_not_draft when publishing a version that is not a draft", async () => {
    const r = await call("POST", `${base}/policies/${POLICY_PII_ID}/publish`, {
      body: stageBody(2, "idem-key-publish-0003"),
    });
    expect(r.status).toBe(422);
    expect(r.body).toMatchObject({ code: "invalid_schema", reason: "policy_not_draft" });
  });

  it("retires a published policy and refuses retiring a draft", async () => {
    const ok = await call("POST", `${base}/policies/${POLICY_PII_ID}/retire`, {
      body: stageBody(2, "idem-key-retire-0001"),
    });
    expect(ok.status).toBe(201);
    expect(ok.body["intent"]["action_kind"]).toBe("governance_policy_publish");
    const bad = await call("POST", `${base}/policies/${POLICY_DRAFT_READY_ID}/retire`, {
      body: stageBody(1, "idem-key-retire-0002"),
    });
    expect(bad.status).toBe(422);
    expect(bad.body).toMatchObject({ code: "invalid_schema", reason: "policy_not_published" });
  });

  it("is 403 for any role without govpolicy.manage on writes", async () => {
    for (const role of ["viewer", "analyst", "auditor"]) {
      const r = await call("POST", `${base}/policies/${POLICY_PII_ID}/retire`, {
        body: stageBody(2),
        role,
      });
      expect(r.status, role).toBe(403);
      expect(r.body["code"]).toBe("forbidden");
    }
    const steward = await call("POST", `${base}/policies/${POLICY_PII_ID}/retire`, {
      body: stageBody(2, "idem-key-retire-0009"),
      role: "steward",
    });
    expect(steward.status).toBe(201);
  });

  it("is 409 policy_draft_exists on creating over an open draft and policy_exists for another customer's id", async () => {
    const rules = [
      { rule_id: "o", kind: "required_owner", applies_to: {}, params: { min_owners: 2 } },
    ];
    const body = { display_name: "x", mode: "audit", severity: "low", rules };
    const open = await call("POST", `${base}/policies`, {
      body: { ...body, policy_id: POLICY_DRAFT_READY_ID },
    });
    expect(open.status).toBe(409);
    expect(open.body).toMatchObject({ code: "stale_version", reason: "policy_draft_exists" });
    const taken = await call("POST", `${base}/policies`, {
      body: { ...body, policy_id: POLICY_OTHER_CUSTOMER_ID },
    });
    expect(taken.body).toMatchObject({ code: "stale_version", reason: "policy_exists" });
  });
});

describe("governance policy mock: violations and evidence", () => {
  it("lists open, excepted, resolved and agent-version violations and filters them", async () => {
    const all = await call("GET", `${base}/violations`);
    const status = (id: string): string =>
      all.body["items"].find((v: Body) => v["violation"]["violation_id"] === id)["violation"][
        "status"
      ];
    expect(status(VIOLATION_OPEN_ID)).toBe("open");
    expect(status(VIOLATION_EXCEPTED_ID)).toBe("excepted");
    expect(status(VIOLATION_RESOLVED_ID)).toBe("resolved");
    const open = await call("GET", `${base}/violations?status=open&severity=medium`);
    expect(open.body["items"].map((v: Body) => v["violation"]["violation_id"])).toEqual([
      VIOLATION_AGENT_ID,
    ]);
    const paged = await call("GET", `${base}/violations?limit=2`);
    expect(paged.body["next_cursor"]).toBe("page-2");
  });

  it("has one agent-version subject and evidence of every linkable kind", async () => {
    const agent = await call("GET", `${base}/violations/${VIOLATION_AGENT_ID}`);
    expect(agent.body["violation"]["subject"]["entity_type"]).toBe("agent_version");
    const open = await call("GET", `${base}/violations/${VIOLATION_OPEN_ID}`);
    const evidence: Body[] = open.body["violation"]["evidence"];
    expect(evidence.map((e) => [e["evidence_kind"], e["ref"]])).toEqual([
      ["catalog_entity", EVIDENCE_ENTITY_REF],
      ["relation", EVIDENCE_RELATION_REF],
      ["interaction_record", EVIDENCE_INTERACTION_REF],
      ["audit_record", EVIDENCE_AUDIT_REF],
      ["aggregate_window", expect.any(String)],
    ]);
    const resolved = await call("GET", `${base}/violations/${VIOLATION_RESOLVED_ID}`);
    expect(resolved.body["violation"]["resolution"]["reason_code"]).toBe("subject_remediated");
  });

  it("is 404 for an unknown violation", async () => {
    expect((await call("GET", `${base}/violations/viol-nope-001`)).status).toBe(404);
  });
});

describe("governance policy mock: exceptions", () => {
  const path = (id: string): string => `${base}/violations/${id}/exception-requests`;
  const as = { role: "steward" };
  const request = (over: Body = {}): Body => ({
    justification_code: "business_continuity",
    justification_text: "Synthetic justification for the test.",
    expires_at: isoInDays(30),
    ...over,
  });

  it("lists a requested and an approved exception", async () => {
    const r = await call("GET", `${base}/exceptions`);
    const byId = Object.fromEntries(
      r.body["items"].map((e: Body) => [e["exception"]["exception_id"], e["exception"]]),
    );
    expect(byId[EXCEPTION_REQUESTED_ID]["status"]).toBe("requested");
    expect(byId[EXCEPTION_APPROVED_ID]["status"]).toBe("approved");
    const approved = await call("GET", `${base}/exceptions?status=approved`);
    expect(approved.body["items"]).toHaveLength(1);
  });

  it("opens a review item and lists the new exception as requested", async () => {
    const r = await call("POST", path(VIOLATION_OPEN_ID), { ...as, body: request() });
    expect(r.status).toBe(201);
    expect(r.body["review_item_id"]).toMatch(/^review-exc-new-/);
    expect(r.body["exception"]["status"]).toBe("requested");
    const list = await call("GET", `${base}/exceptions?violation_id=${VIOLATION_OPEN_ID}`);
    expect(list.body["items"]).toHaveLength(1);
  });

  it("refuses with a readable problem detail on the refused violation", async () => {
    const r = await call("POST", path(VIOLATION_REFUSED_ID), { ...as, body: request() });
    expect(r.status).toBe(409);
    expect(r.body).toMatchObject({ code: "stale_version", reason: "violation_not_open" });
    expect(String(r.body["detail"]).length).toBeGreaterThan(10);
  });

  it("needs action.propose: an analyst may request, an admin or viewer may not", async () => {
    expect(
      (await call("POST", path(VIOLATION_OPEN_ID), { role: "analyst", body: request() })).status,
    ).toBe(201);
    for (const role of ["admin", "viewer", "auditor"]) {
      const r = await call("POST", path(VIOLATION_OPEN_ID), { role, body: request() });
      expect(r.status, role).toBe(403);
    }
  });

  it("refuses a malformed justification with invalid_justification", async () => {
    for (const over of [{ justification_code: "Bad Code" }, { justification_text: "" }]) {
      const r = await call("POST", path(VIOLATION_OPEN_ID), { ...as, body: request(over) });
      expect(r.body).toMatchObject({ code: "invalid_schema", reason: "invalid_justification" });
    }
  });

  it("refuses a violation that is not open and an expiry out of range", async () => {
    const closed = await call("POST", path(VIOLATION_EXCEPTED_ID), { ...as, body: request() });
    expect(closed.body).toMatchObject({ code: "stale_version", reason: "violation_not_open" });
    const far = await call("POST", path(VIOLATION_OPEN_ID), {
      ...as,
      body: request({ expires_at: isoInDays(400) }),
    });
    expect(far.body).toMatchObject({ code: "invalid_schema", reason: "invalid_exception_expiry" });
    const past = await call("POST", path(VIOLATION_OPEN_ID), {
      ...as,
      body: request({ expires_at: isoInDays(-1) }),
    });
    expect(past.status).toBe(422);
  });
});

describe("governance policy mock: bindings and status", () => {
  it("serves three bindings across points with their capability", async () => {
    const r = await call("GET", `${base}/bindings`);
    const items: Body[] = r.body["items"];
    expect(items.map((b) => b["binding"]["point"])).toEqual(["gateway", "sdk", "budget"]);
    expect(items[0]?.["binding"]["binding_id"]).toBe(BINDING_GATEWAY_ID);
    expect(items[0]?.["capability"]["can_block"]).toBe(true);
    expect(items[1]?.["capability"]["can_block"]).toBe(false);
    const sdk = await call("GET", `${base}/bindings?point=sdk`);
    expect(sdk.body["items"]).toHaveLength(1);
  });

  it("serves the same capability table as the frontend fallback mirror", () => {
    expect(tableFromViews(MOCK_POINTS as unknown as readonly PointCapabilityView[])).toEqual(
      POINT_CAPABILITIES,
    );
  });

  it("reports one rule kind as evaluator-unavailable and the capability table", async () => {
    const r = await call("GET", `${GOVPOLICY_API}/status`);
    const unavailable = r.body["rule_kinds"].filter((k: Body) => k["status"] !== "available");
    expect(unavailable).toEqual([
      { kind: UNAVAILABLE_RULE_KIND, status: "evaluator_unavailable", reason: expect.any(String) },
    ]);
    expect(r.body["points"]).toEqual(MOCK_POINTS);
    expect(r.body["runs_truncated"]).toBe(false);
  });
});

describe("governance policy mock: engine off", () => {
  it("answers 503 dependency_transient with reason capability_unavailable on every domain route", async () => {
    const root = `${GOVPOLICY_API}/domains/${encodeURIComponent(GOVPOLICY_DOMAIN_ENGINE_OFF)}`;
    for (const [method, route] of [
      ["GET", `${root}/policies`],
      ["GET", `${root}/violations`],
      ["GET", `${root}/exceptions`],
      ["GET", `${root}/bindings`],
      ["PUT", `${root}/policies/${POLICY_PII_ID}/draft`],
    ] as const) {
      const r = await call(method, route);
      expect(r.status, route).toBe(503);
      expect(r.body).toMatchObject({
        code: "dependency_transient",
        reason: "capability_unavailable",
      });
    }
  });
});

describe("governance policy mock: forbidden domain", () => {
  it("answers 403 forbidden on every domain route", async () => {
    const root = `${GOVPOLICY_API}/domains/${encodeURIComponent(GOVPOLICY_DOMAIN_FORBIDDEN)}`;
    const routes: [string, string][] = [
      ["GET", `${root}/policies`],
      ["POST", `${root}/policies`],
      ["GET", `${root}/policies/${POLICY_PII_ID}`],
      ["GET", `${root}/policies/${POLICY_PII_ID}/versions`],
      ["PUT", `${root}/policies/${POLICY_PII_ID}/draft`],
      ["POST", `${root}/policies/${POLICY_PII_ID}/publish`],
      ["POST", `${root}/policies/${POLICY_PII_ID}/retire`],
      ["GET", `${root}/violations`],
      ["GET", `${root}/violations/${VIOLATION_OPEN_ID}`],
      ["POST", `${root}/violations/${VIOLATION_OPEN_ID}/exception-requests`],
      ["GET", `${root}/exceptions`],
      ["GET", `${root}/bindings`],
    ];
    for (const [method, route] of routes) {
      const r = await call(method, route);
      expect(r.status, `${method} ${route}`).toBe(403);
      expect(r.body["code"]).toBe("forbidden");
    }
  });
});

describe("governance policy mock: fixtures carry no content", () => {
  const FORBIDDEN_KEYS = new Set(["text", "content", "prompt", "response"]);

  function walk(value: unknown, path: string, found: string[]): void {
    if (Array.isArray(value)) {
      value.forEach((v, i) => walk(v, `${path}[${i}]`, found));
    } else if (typeof value === "object" && value !== null) {
      for (const [key, child] of Object.entries(value)) {
        if (FORBIDDEN_KEYS.has(key)) found.push(`${path}.${key}`);
        walk(child, `${path}.${key}`, found);
      }
    }
  }

  it("has no text, content, prompt or response key anywhere", () => {
    const found: string[] = [];
    walk(governancePolicyFixtures(), "fixtures", found);
    expect(found).toEqual([]);
  });

  it("walks real structure (guards against an empty fixture set)", () => {
    expect(governancePolicyFixtures().length).toBeGreaterThan(10);
  });

  it("uses no GUID-like or long hex ids", () => {
    const text = JSON.stringify(governancePolicyFixtures());
    expect(text).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i);
    // The pseudonymous principal is `p-` plus a repeated digit, the contract's own shape.
    expect(text.replace(/p-([01])\1{63}/g, "p-x").replace(/sha256:[0-9]{64}/g, "d")).not.toMatch(
      /[0-9a-f]{32,}/i,
    );
  });
});
