import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-127 item 6: AI system register mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/risk/router.py under /api/v1/risk:
 *
 * - every domain lists one registered system (RISK_SYSTEM_ID) with a recorded tier, one draft
 *   with none, and one assessment version in review;
 * - RISK_DOMAIN_OFF answers `available: false` (the register is switched off);
 * - RISK_DOMAIN_EMPTY answers an empty register; any other domain the same two systems.
 * Writes answer plausible bodies; nothing is stored between requests. Every call needs a token.
 */

export const RISK_DOMAIN = "commercial:e2e:sandbox:domain:finance";
export const RISK_DOMAIN_OFF = "commercial:e2e:sandbox:domain:risk-off";
export const RISK_DOMAIN_EMPTY = "commercial:e2e:sandbox:domain:risk-empty";
export const RISK_SYSTEM_ID = "claims-triage";
const PERSON = `commercial:e2e:entra:person:p-${"1".repeat(64)}`;
const REVIEWER = `commercial:e2e:entra:person:p-${"2".repeat(64)}`;
const NOW = "2026-12-01T09:00:00Z";
const ETAG = '"mock-1"';
const PREFIX = "/api/v1/risk";

const QUESTIONS = [
  [
    "purpose-documented",
    "purpose",
    "Is the purpose of the system written down and agreed by its owners?",
  ],
  [
    "affects-people-decisions",
    "affected_people",
    "Do the system's outputs feed decisions about individual people?",
  ],
  [
    "human-review-of-outputs",
    "human_oversight",
    "Does a person review outputs before they are used for a decision?",
  ],
] as const;

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ETag: ETAG, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function determination() {
  return {
    determination_id: "rd-0001",
    ai_system_id: RISK_SYSTEM_ID,
    framework: "internal",
    tier: "limited",
    questionnaire_id: "ai-use-v1",
    questionnaire_version: "1",
    answers: QUESTIONS.map(([id]) => ({ question_id: id, answer: "unknown", note: "" })),
    determined_by: PERSON,
    determined_at: NOW,
  };
}

function system(id: string, name: string, state: string, withTier: boolean) {
  return {
    ai_system_id: id,
    version: 2,
    domain_id: RISK_DOMAIN,
    display_name: name,
    member_ids: ["commercial:e2e:catalog:agent:sample-agent"],
    owner_ids: [PERSON],
    intended_use: "Synthetic intended use for the mock.",
    state,
    current_determination_id: withTier ? "rd-0001" : null,
    created_at: NOW,
    updated_at: NOW,
    etag: ETAG,
    current_determination: withTier ? determination() : null,
  };
}

function assessment() {
  return {
    assessment_id: "ia-0001",
    ai_system_id: RISK_SYSTEM_ID,
    version: 1,
    status: "approved",
    template_id: "impact-v1",
    sections: [
      {
        section_id: "intended-use",
        title: "Intended use and context",
        narrative: "Synthetic.",
        control_ids: ["ac-2"],
      },
    ],
    review_item_id: "00000000-0000-4000-8000-000000000127",
    approved_at: NOW,
    authored_by: PERSON,
    decided_by: REVIEWER,
    review_reason: null,
    created_at: NOW,
    updated_at: NOW,
    etag: ETAG,
  };
}

const SYSTEMS_PATH = /^\/api\/v1\/risk\/domains\/([^/]+)\/systems$/;
const SYSTEM_PATH = /^\/api\/v1\/risk\/domains\/([^/]+)\/systems\/([^/]+)(\/[a-z/0-9.-]*)?$/;

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined || !url.pathname.startsWith(PREFIX)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const method = ctx.req.method ?? "GET";
  if (url.pathname === `${PREFIX}/questionnaires/ai-use-v1`) {
    send(ctx, 200, {
      template_id: "ai-use-v1",
      version: "1",
      framework: "internal",
      title: "AI use questionnaire",
      questions: QUESTIONS.map(([id, topic, text]) => ({
        question_id: id,
        topic,
        text,
        required: true,
      })),
      tiers: ["prohibited", "high", "limited", "minimal", "not_determined"],
    });
    return true;
  }
  const list = SYSTEMS_PATH.exec(url.pathname);
  if (list !== null) {
    const domain = decodeURIComponent(list[1] ?? "");
    if (method === "POST") {
      void ctx
        .readBody()
        .then(() => send(ctx, 201, system("new-system", "New system", "draft", false)));
      return true;
    }
    if (domain === RISK_DOMAIN_OFF) {
      send(ctx, 200, {
        available: false,
        unavailable_reason: "setting_off",
        items: [],
        truncated: false,
      });
      return true;
    }
    const items =
      domain === RISK_DOMAIN_EMPTY
        ? []
        : [
            system(RISK_SYSTEM_ID, "Claims triage", "registered", true),
            system("fraud-review", "Fraud review", "draft", false),
          ];
    send(ctx, 200, { available: true, unavailable_reason: null, items, truncated: false });
    return true;
  }
  const one = SYSTEM_PATH.exec(url.pathname);
  if (one === null) return false;
  const rest = one[3] ?? "";
  if (method !== "GET") {
    void ctx.readBody().then(() => {
      if (rest === "/determinations") send(ctx, 201, determination());
      else if (rest.startsWith("/assessments")) send(ctx, 200, assessment());
      else send(ctx, 200, system(RISK_SYSTEM_ID, "Claims triage", "registered", true));
    });
    return true;
  }
  if (rest === "/determinations") {
    send(ctx, 200, { items: [determination()], truncated: false });
  } else if (rest === "/assessments") {
    send(ctx, 200, { items: [assessment()], truncated: false });
  } else if (rest === "") {
    send(ctx, 200, system(RISK_SYSTEM_ID, "Claims triage", "registered", true));
  } else {
    send(ctx, 200, assessment());
  }
  return true;
};
