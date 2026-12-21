import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-130 item 6: attestation campaigns mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/catalog/attestation/router.py under
 * /api/v1/catalog/attestations/domains/{domain}:
 *
 * - the campaign list answers one active campaign (CAMPAIGN_ID) in any domain;
 * - the obligations list answers an overdue one and an attested one for the caller;
 * - the evidence answers counts and a digest; every write answers a plausible body.
 * Nothing is stored between requests.
 */

export const CAMPAIGN_ID = "q1-agents";
export const ATTESTATION_ID = `att-${"1".repeat(32)}`;
const PREFIX = "/api/v1/catalog/attestations/domains/";
const NOW = "2026-12-01T09:00:00Z";
const ETAG = '"mock-att-1"';
const SUBJECT = "commercial:e2e:catalog:agent:sample-agent";
const PERSON = `commercial:e2e:entra:person:p-${"3".repeat(64)}`;

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ETag: ETAG, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function campaign(domain: string, status = "active") {
  return {
    campaign_id: CAMPAIGN_ID,
    domain_id: domain,
    title: "Quarterly agent review",
    attestation_kind: "agent_attestation",
    tags: [],
    first_due_at: "2026-12-20T00:00:00Z",
    cadence_days: 90,
    reminder_offsets_days: [7, 1],
    escalation_days: 7,
    valid_for_days: 365,
    status,
    version: 1,
    created_at: NOW,
    updated_at: NOW,
    activated_at: NOW,
    closed_at: status === "closed" ? NOW : null,
    etag: ETAG,
  };
}

function obligation(domain: string, id: string, status: string, subject = SUBJECT) {
  const attested = status === "attested";
  return {
    attestation_id: id,
    canonical_id: `commercial:e2e:neurosphere:attestation:${id}`,
    campaign_id: CAMPAIGN_ID,
    domain_id: domain,
    subject_id: subject,
    attestation_kind: "agent_attestation",
    cycle: 1,
    status,
    statement_code: attested ? "still_owned" : null,
    due_at: "2026-12-20T00:00:00Z",
    attested_by: attested ? PERSON : null,
    attested_at: attested ? NOW : null,
    evidence_ids: [],
    corrects: null,
    overdue_at: status === "overdue" ? NOW : null,
    waived_at: null,
    review_item_id: null,
    review_state: null,
    is_mine: true,
    curator_attests: false,
    owner_count: 1,
    etag: ETAG,
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  if (!path.startsWith(PREFIX)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const rest = path.slice(PREFIX.length).split("/");
  const domain = decodeURIComponent(rest[0] ?? "");
  const kind = rest[1] ?? "";
  const method = ctx.req.method ?? "GET";
  if (kind === "campaigns") {
    const tail = rest.slice(3);
    if (rest.length === 2) {
      if (method === "POST") {
        void ctx.readBody().then(() => send(ctx, 201, campaign(domain, "draft")));
        return true;
      }
      send(ctx, 200, { available: true, items: [campaign(domain)], truncated: false });
      return true;
    }
    if (tail[0] === "evidence") {
      send(ctx, 200, {
        campaign_id: CAMPAIGN_ID,
        domain_id: domain,
        attestation_kind: "agent_attestation",
        campaign_status: "active",
        generated_at: NOW,
        counts: { pending: 0, attested: 1, overdue: 1, waived: 0 },
        total: 2,
        truncated: false,
        attestations: [],
        sha256: `sha256:${"a".repeat(64)}`,
      });
      return true;
    }
    if (method === "POST") {
      void ctx
        .readBody()
        .then(() => send(ctx, 200, campaign(domain, tail[0] === "close" ? "closed" : "active")));
      return true;
    }
    send(ctx, 200, campaign(domain));
    return true;
  }
  if (kind === "obligations") {
    if (rest.length === 2) {
      send(ctx, 200, {
        available: true,
        items: [
          obligation(domain, ATTESTATION_ID, "overdue"),
          obligation(domain, `att-${"2".repeat(32)}`, "attested", `${SUBJECT}-two`),
        ],
        truncated: false,
      });
      return true;
    }
    if (method === "POST") {
      void ctx.readBody().then(() => send(ctx, 200, obligation(domain, rest[2] ?? "", "attested")));
      return true;
    }
    send(ctx, 200, obligation(domain, rest[2] ?? ATTESTATION_ID, "overdue"));
    return true;
  }
  return false;
};
