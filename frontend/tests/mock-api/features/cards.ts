import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-131 item 6: agent and model card mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/cards/router.py and evaluation/safety/router.py:
 *
 * - `GET /api/v1/cards/domains/{d}/agent-versions/{id}` answers one card whose fields name a
 *   source or say `not_recorded`; the model route answers a model card;
 * - the export routes answer the same card (`format=markdown` answers markdown text);
 * - `CARD_SUBJECT_GHOST` answers 404; `GET .../records` lists one stored record; writes answer
 *   201 with a plausible record. Nothing is stored between requests. Every call needs a token.
 */

export const CARD_SUBJECT = "commercial:e2e:foundry:agent_version:sample-agent/v1";
export const CARD_MODEL = "commercial:e2e:foundry:model_deployment:sample-model";
export const CARD_SUBJECT_GHOST = "commercial:e2e:foundry:agent_version:ghost/v9";
const PERSON = `commercial:e2e:entra:person:p-${"1".repeat(64)}`;
const NOW = "2026-12-01T09:00:00Z";
const CARDS = "/api/v1/cards/";
const SAFETY = "/api/v1/evaluation/safety/";
export const DISCLAIMER =
  "This card lists recorded facts. NeuroSphere does not assess, certify or guarantee safety, compliance or fitness for use.";

function send(
  ctx: FeatureMockContext,
  status: number,
  body: unknown,
  type = "application/json",
): void {
  ctx.res.writeHead(status, {
    "content-type": status < 300 ? type : "application/problem+json",
    ...ctx.cors,
  });
  ctx.res.end(typeof body === "string" ? body : JSON.stringify(body));
}

function record() {
  return {
    schema_version: "1.0.0",
    record_id: "sr-0000000000000000000000000000000000000000000000aa",
    cloud: "commercial",
    customer_id: "e2e",
    domain_id: "commercial:e2e:catalog:domain:finance",
    subject_id: CARD_SUBJECT,
    method: "red_team_automated",
    origin: "imported",
    tool_ref: "example-red-team-tool",
    attack_categories: ["jailbreak"],
    performed_at: "2026-11-30T10:00:00Z",
    performed_by: null,
    findings_by_severity: { critical: 0, high: 2, medium: null, low: null, info: null },
    passed: null,
    evidence_refs: ["artifact-7f3a2b"],
    imported_artifact_sha256: null,
    dataset: { dataset_id: "support-safety-suite", dataset_version: "2026.3" },
    recorded_by: PERSON,
    recorded_at: NOW,
  };
}

function field(
  field_id: string,
  value: string | null,
  source_kind: string,
  source_ref: string | null,
) {
  return { field_id, value, source_kind, source_ref };
}

function card(kind: "agent_card" | "model_card", subject: string) {
  const agent = kind === "agent_card";
  const fields = agent
    ? [
        field(
          "agent",
          `Sample agent (commercial:e2e:foundry:agent:sample-agent)`,
          "catalog",
          subject,
        ),
        field("version_label", "v1", "catalog", subject),
        field("lifecycle_status", "active", "catalog", subject),
        field("approval", "state approved; reason code review_passed", "catalog", subject),
        field("models", CARD_MODEL, "catalog", "commercial:e2e:neurosphere:uses_model:e1"),
        field("intended_use", null, "not_recorded", null),
        field(
          "risk_tier",
          `recorded by ${PERSON} on 2026-11-02T00:00:00Z against questionnaire ai-use-v1 1: limited`,
          "risk",
          "det-0001",
        ),
        field(
          "eval_groundedness",
          "0.82 on a scale of 0 to 1, 400 items; uncertainty bootstrap at level 0.95, 0.78 to 0.86; judge llm_judge; calibration calibrated; dataset ds:golden version 2026.09.1; completed 2026-10-10T00:00:00Z",
          "evaluation",
          "evaluation:eval-0001",
        ),
        field("eval_safety", null, "not_recorded", null),
        field(
          "safety_evaluation",
          "red team automated (imported) performed 2026-11-30T10:00:00Z; findings: critical 0, high 2, medium not reported, low not reported, info not reported; pass flag not reported",
          "safety_evaluation",
          record().record_id,
        ),
        field("open_policy_violations", "0 open violations", "policy", subject),
      ]
    : [
        field("model_name", "sample-model", "catalog", subject),
        field("provider", "azure_openai", "catalog", subject),
        field("max_output_tokens", null, "not_recorded", null),
      ];
  return {
    schema_version: "1.0.0",
    card_id: "card-00000000000000000000000000000001",
    card_kind: kind,
    subject_id: subject,
    generated_at: NOW,
    fields,
    export_sha256: "ab".repeat(32),
    scope_note: null,
    template_version: "1",
    disclaimer: DISCLAIMER,
    labels: Object.fromEntries(fields.map((f) => [f.field_id, f.field_id.replaceAll("_", " ")])),
    customer_authored: ["description", "intended_use"],
    safety_records: agent ? [record()] : [],
    safety_truncated: false,
  };
}

const CARD_PATH =
  /^\/api\/v1\/cards\/domains\/[^/]+\/(exports\/)?(agent-versions|model-deployments)\/(.+)$/;
const RECORDS_PATH =
  /^\/api\/v1\/evaluation\/safety\/domains\/[^/]+\/subjects\/(.+)\/records(\/from-evaluation\/.+)?$/;

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  if (!url.pathname.startsWith(CARDS) && !url.pathname.startsWith(SAFETY)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const method = ctx.req.method ?? "GET";
  const cardMatch = CARD_PATH.exec(url.pathname);
  if (cardMatch !== null) {
    const subject = decodeURIComponent(cardMatch[3] ?? "");
    if (subject === CARD_SUBJECT_GHOST) {
      send(ctx, 404, { title: "Not found", status: 404, reason: "card_subject_not_found" });
      return true;
    }
    const kind = cardMatch[2] === "model-deployments" ? "model_card" : "agent_card";
    if (cardMatch[1] !== undefined && url.searchParams.get("format") === "markdown") {
      send(ctx, 200, `# Card\n\n> ${DISCLAIMER}\n`, "text/markdown");
      return true;
    }
    send(ctx, 200, card(kind, subject));
    return true;
  }
  const records = RECORDS_PATH.exec(url.pathname);
  if (records === null) return false;
  if (method === "POST") {
    void ctx.readBody().then(() => send(ctx, 201, record()));
    return true;
  }
  send(ctx, 200, {
    available: true,
    unavailable_reason: null,
    items: [record()],
    truncated: false,
  });
  return true;
};
