import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-132 item 5: incidents and alert-rules mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/incidents/router.py under /api/v1/incidents and
 * /api/v1/admin/alert-rules:
 *
 * - the list answers one open incident (INCIDENT_ID) in any domain, filtered by status;
 * - `entity_id` answers the open incident only for INCIDENT_SUBJECT (the map's lookup);
 * - the detail answers it with an opened entry and a comment; writes answer plausible bodies;
 * - the rules list answers one enabled rule. Nothing is stored between requests.
 */

export const INCIDENT_ID = "inc-0123456789abcdef01234567-1";
export const INCIDENT_SUBJECT = "commercial:e2e:catalog:agent:sample-agent";
const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const NOW = "2026-12-01T09:00:00Z";
const ETAG = '"mock-inc-1"';
const PREFIX = "/api/v1/incidents";
const RULES = "/api/v1/admin/alert-rules";
const STEWARD = `commercial:e2e:entra:person:p-${"3".repeat(64)}`;

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ETag: ETAG, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function incident(status = "open") {
  return {
    incident_id: INCIDENT_ID,
    version: 1,
    etag: ETAG,
    domain_id: DOMAIN,
    title: "Policy violation alert (rule violations)",
    severity: "high",
    status,
    source: "policy_violation",
    owner_id: null,
    alert_rule_id: "violations",
    subject_id: INCIDENT_SUBJECT,
    opened_at: NOW,
    acknowledged_at: status === "acknowledged" ? NOW : null,
    resolved_at: status === "resolved" ? NOW : null,
    last_signal_at: NOW,
    signal_count: 1,
    previous_incident_id: null,
    links: [{ link_kind: "policy_violation", ref: "violation-0001" }],
    affected_entity_ids: [INCIDENT_SUBJECT],
    ticket_refs: [],
  };
}

function rule() {
  return {
    alert_rule_id: "violations",
    version: 1,
    etag: ETAG,
    domain_id: DOMAIN,
    display_name: "High policy violations",
    source: "policy_violation",
    conditions: { min_severity: "high", count_threshold: 1, window_minutes: 60 },
    on_match: "notify_and_open_incident",
    enabled: true,
    severity: "high",
    cooldown_minutes: 15,
  };
}

const MOVES: Record<string, string> = {
  acknowledge: "acknowledged",
  resolve: "resolved",
  reopen: "open",
};

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  if (!path.startsWith(PREFIX) && !path.startsWith(RULES)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const method = ctx.req.method ?? "GET";
  if (path === RULES) {
    if (method === "POST") {
      void ctx.readBody().then(() => send(ctx, 201, rule()));
      return true;
    }
    send(ctx, 200, { available: true, items: [rule()] });
    return true;
  }
  if (path.startsWith(`${RULES}/`)) {
    send(ctx, 200, { ...rule(), enabled: !path.endsWith("/disable") });
    return true;
  }
  if (path === PREFIX) {
    const status = url.searchParams.get("status");
    const entity = url.searchParams.get("entity_id");
    const matches =
      (status === null || status === "" || status === "open") &&
      (entity === null || entity === INCIDENT_SUBJECT);
    send(ctx, 200, { available: true, items: matches ? [incident()] : [], truncated: false });
    return true;
  }
  const action = /^\/api\/v1\/incidents\/[^/]+\/([a-z]+)$/.exec(path)?.[1];
  if (action !== undefined && method === "POST") {
    void ctx.readBody().then(() => send(ctx, 200, incident(MOVES[action] ?? "open")));
    return true;
  }
  send(ctx, 200, {
    ...incident(),
    timeline: [
      {
        entry_id: `${INCIDENT_ID}:opened`,
        at: NOW,
        entry_kind: "opened",
        actor_id: null,
        status_from: null,
        status_to: null,
        ref: null,
        repeat_count: null,
        note: "",
      },
      {
        entry_id: `${INCIDENT_ID}:v00002`,
        at: NOW,
        entry_kind: "note",
        actor_id: STEWARD,
        status_from: null,
        status_to: null,
        ref: null,
        repeat_count: null,
        note: "Synthetic comment <b>not markup</b>",
      },
    ],
  });
  return true;
};
