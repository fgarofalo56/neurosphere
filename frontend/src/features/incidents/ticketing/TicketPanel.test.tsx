import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import type { IncidentDetailView } from "../types";
import { TicketPanel } from "./TicketPanel";
import { TICKET_STRINGS } from "./strings";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const ID = "inc-0123456789abcdef01234567-1";
const DOMAIN = "commercial:test:catalog:domain:finance";
const INTENT = "00000000-0000-4000-8000-000000000001";
const BODY = `NeuroSphere incident ${ID}\n\nSeverity: high\n<script>not markup</script>\n`;

function incident(refs: IncidentDetailView["ticket_refs"] = []): IncidentDetailView {
  return {
    incident_id: ID,
    version: 1,
    etag: '"e-1"',
    domain_id: DOMAIN,
    title: "Policy violation alert",
    severity: "high",
    status: "open",
    source: "policy_violation",
    owner_id: null,
    alert_rule_id: "violations",
    subject_id: null,
    opened_at: "2026-12-20T09:00:00Z",
    acknowledged_at: null,
    resolved_at: null,
    last_signal_at: "2026-12-20T09:00:00Z",
    signal_count: 1,
    previous_incident_id: null,
    links: [],
    affected_entity_ids: [],
    ticket_refs: refs,
    timeline: [],
  } as IncidentDetailView;
}

function panel(intents: unknown[] = [], available = true) {
  return {
    incident_id: ID,
    etag: '"e-1"',
    systems: [
      {
        system: "github_issues",
        display_name: "GitHub Issues",
        status: "built",
        available,
        reason: available ? null : "tickets_github_disabled",
        verification_file: "docs/connectors/verification/github-issues.md",
      },
      {
        system: "jira",
        display_name: "Jira",
        status: "not_built",
        available: false,
        reason: "no service credential option (docs/connectors/verification/jira.md)",
        verification_file: "docs/connectors/verification/jira.md",
      },
    ],
    preview: available
      ? {
          system: "github_issues",
          host: "api.github.com",
          repository: "example-org/ns-tickets",
          title: `[NeuroSphere] high incident ${ID}`,
          body: BODY,
          labels: [],
          undo: "Undo closes the issue with a comment; it is never deleted.",
          entities_hidden: 2,
        }
      : null,
    preview_reason: available ? null : "tickets_github_disabled",
    intents,
    ticket_count: 0,
  };
}

const json = (b: unknown, status = 200): Response =>
  new Response(JSON.stringify(b), {
    status,
    headers: { "content-type": status < 300 ? "application/json" : "application/problem+json" },
  });

interface Call {
  readonly method: string;
  readonly path: string;
  readonly search: string;
  readonly ifMatch: string | null;
  readonly body: unknown;
}

function setup(answer: (call: Call) => Response, incidentView = incident()) {
  const calls: Call[] = [];
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl: (input, init) => {
      const url = new URL(typeof input === "string" ? input : (input as Request).url);
      const raw = typeof init?.body === "string" ? init.body : undefined;
      const call = {
        method: init?.method ?? "GET",
        path: url.pathname,
        search: url.search,
        ifMatch: new Headers(init?.headers).get("If-Match"),
        body: raw === undefined ? undefined : JSON.parse(raw),
      };
      calls.push(call);
      return Promise.resolve(answer(call));
    },
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter>
        <TicketPanel incident={incidentView} />
      </MemoryRouter>
    </QueryProvider>,
  );
  return calls;
}

describe("TicketPanel", () => {
  it("loads nothing until asked, then shows the exact body verbatim", async () => {
    const calls = setup(() => json(panel()));
    expect(calls).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: TICKET_STRINGS.open, hidden: true }));
    const body = await screen.findByTestId("ticket-preview-body");
    expect(body.textContent).toBe(BODY);
    expect(document.querySelector("script")).toBeNull();
    expect(calls[0]?.path).toBe(`/api/v1/incidents/${ID}/tickets`);
    expect(calls[0]?.search).toMatch(/idempotency_key=ticket-/);
    expect(screen.getByTestId("ticket-system-jira").textContent).toContain(
      "docs/connectors/verification/jira.md",
    );
    expect(screen.getByText(TICKET_STRINGS.hidden(2), { exact: false })).toBeTruthy();
  });

  it("requests the ticket with the key the preview was rendered for", async () => {
    const calls = setup((call) =>
      call.method === "POST"
        ? json({ intent: { intent: { intent_id: INTENT } }, ticket: panel().preview }, 201)
        : json(panel()),
    );
    fireEvent.click(screen.getByRole("button", { name: TICKET_STRINGS.open, hidden: true }));
    fireEvent.click(await screen.findByTestId("ticket-request"));
    await screen.findByTestId("ticket-requested");
    const post = calls.find((c) => c.method === "POST");
    const key = new URLSearchParams(calls[0]?.search ?? "").get("idempotency_key");
    expect(post?.path).toBe(`/api/v1/incidents/${ID}/tickets/draft`);
    expect(post?.body).toMatchObject({ idempotency_key: key, allow_additional: false });
    expect(
      screen.getByRole("link", { name: TICKET_STRINGS.openAction, hidden: true }),
    ).toBeTruthy();
  });

  it("records a succeeded request with If-Match", async () => {
    const intents = [
      { intent_id: INTENT, state: "succeeded", created_at: "2026-12-20T09:00:00Z", linked: false },
    ];
    const calls = setup((call) =>
      call.method === "POST" ? json(incident()) : json(panel(intents)),
    );
    fireEvent.click(screen.getByRole("button", { name: TICKET_STRINGS.open, hidden: true }));
    fireEvent.click(await screen.findByTestId(`ticket-record-${INTENT}`));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/tickets/link"))).toBe(true));
    const link = calls.find((c) => c.path.endsWith("/tickets/link"));
    expect(link?.ifMatch).toBe('"e-1"');
    expect(link?.body).toEqual({ intent_id: INTENT });
    // An active request blocks a second one until allow_additional is ticked.
    expect((screen.getByTestId("ticket-request") as HTMLButtonElement).disabled).toBe(true);
  });

  it("says why when GitHub Issues is not available", async () => {
    setup(() => json(panel([], false)));
    fireEvent.click(screen.getByRole("button", { name: TICKET_STRINGS.open, hidden: true }));
    const note = await screen.findByTestId("ticket-no-preview");
    expect(note.textContent).toContain("switched off");
    expect(screen.queryByTestId("ticket-request")).toBeNull();
  });

  it("shows recorded tickets as links with canonical keys", () => {
    setup(
      () => json(panel()),
      incident([
        {
          system: "github_issues",
          ticket_key: "example-org/ns-tickets/issues/7",
          url: "https://github.com/example-org/ns-tickets/issues/7",
          created_at: "2026-12-20T09:00:00Z",
        },
      ]),
    );
    const link = screen.getByRole("link", {
      name: "example-org/ns-tickets/issues/7",
      hidden: true,
    });
    expect(link.getAttribute("href")).toBe("https://github.com/example-org/ns-tickets/issues/7");
    expect(link.querySelector('[data-slot="entity-id"]')).not.toBeNull();
  });
});
