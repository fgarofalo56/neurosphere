import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-133 item 6: incident ticket mock (SYNTHETIC data only). Imitates
 * services/api/neurosphere_api/incidents/tickets.py under /api/v1/incidents/{id}/tickets:
 *
 * - the panel answers GitHub Issues available, ServiceNow and Jira not built, the exact ticket
 *   preview and no ticket requests;
 * - the draft answers a drafted ticket_create intent; the link answers the incident.
 *
 * Registered before the incidents mock, which would otherwise answer every incident sub-path.
 */

const PREFIX = "/api/v1/incidents/";
const ETAG = '"mock-inc-1"';
const INTENT_ID = "00000000-0000-4000-8000-0000000000e1";

function send(ctx: FeatureMockContext, status: number, body: unknown): void {
  ctx.res.writeHead(status, { "content-type": "application/json", ETag: ETAG, ...ctx.cors });
  ctx.res.end(JSON.stringify(body));
}

function preview(incidentId: string) {
  return {
    system: "github_issues",
    host: "api.github.com",
    repository: "example-org/ns-tickets",
    title: `[NeuroSphere] high incident ${incidentId}: High policy violations`,
    body: [
      `NeuroSphere incident ${incidentId}`,
      "",
      "Severity: high",
      "Status: open",
      "",
      "This issue holds ids and links only. It was created by a NeuroSphere action that a second person approved.",
      `NeuroSphere ticket marker: nsticket${"0".repeat(32)}`,
      "",
    ].join("\n"),
    labels: [],
    undo: "Undo closes the issue with a comment saying it was created in error; it is never deleted.",
    entities_hidden: 0,
  };
}

function panel(incidentId: string) {
  return {
    incident_id: incidentId,
    etag: ETAG,
    systems: [
      {
        system: "github_issues",
        display_name: "GitHub Issues",
        status: "built",
        available: true,
        reason: null,
        verification_file: "docs/connectors/verification/github-issues.md",
      },
      {
        system: "jira",
        display_name: "Jira",
        status: "not_built",
        available: false,
        reason:
          "no service credential option and no residency facts verified (docs/connectors/verification/jira.md)",
        verification_file: "docs/connectors/verification/jira.md",
      },
      {
        system: "servicenow",
        display_name: "ServiceNow",
        status: "not_built",
        available: false,
        reason:
          "OAuth details and incident create role not verified (docs/connectors/verification/servicenow.md)",
        verification_file: "docs/connectors/verification/servicenow.md",
      },
    ],
    preview: preview(incidentId),
    preview_reason: null,
    intents: [],
    ticket_count: 0,
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const match = /^\/api\/v1\/incidents\/([^/]+)\/tickets(\/draft|\/link)?$/.exec(url.pathname);
  if (match === null || !url.pathname.startsWith(PREFIX)) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  const incidentId = decodeURIComponent(match[1] ?? "");
  const method = ctx.req.method ?? "GET";
  if (match[2] === undefined && method === "GET") {
    send(ctx, 200, panel(incidentId));
    return true;
  }
  if (method !== "POST") return false;
  void ctx.readBody().then(() => {
    if (match[2] === "/draft") {
      send(ctx, 201, {
        intent: { intent: { intent_id: INTENT_ID, state: "drafted" } },
        ticket: preview(incidentId),
      });
    } else {
      send(ctx, 409, { reason: "ticket_not_verified", detail: "the ticket is not verified" });
    }
  });
  return true;
};
