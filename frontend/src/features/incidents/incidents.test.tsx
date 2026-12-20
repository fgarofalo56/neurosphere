import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { AlertRulesPage } from "./AlertRulesPage";
import { IncidentDetailPage } from "./IncidentDetailPage";
import { IncidentsPage } from "./IncidentsPage";
import { STRINGS } from "./strings";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const API = "http://api.test";
const DOMAIN = "commercial:test:catalog:domain:finance";
const STEWARD = `commercial:test:entra:person:p-${"2".repeat(64)}`;
const NOW = "2026-12-01T09:00:00Z";
const ID = "inc-0123456789abcdef01234567-1";
const SUBJECT = "commercial:test:foundry:agent:claims-bot";
const MARKUP_NOTE = "<img src=x onerror=alert(1)> plain";

function incident(status = "open") {
  return {
    incident_id: ID,
    version: 1,
    etag: '"e-1"',
    domain_id: DOMAIN,
    title: "Policy violation alert (rule violations)",
    severity: "high",
    status,
    source: "policy_violation",
    owner_id: null,
    alert_rule_id: "violations",
    subject_id: SUBJECT,
    opened_at: NOW,
    acknowledged_at: null,
    resolved_at: status === "resolved" ? NOW : null,
    last_signal_at: NOW,
    signal_count: 3,
    previous_incident_id: null,
    links: [{ link_kind: "policy_violation", ref: "violation-1" }],
    affected_entity_ids: [SUBJECT],
    ticket_refs: [],
  };
}

function detail(status = "open") {
  return {
    ...incident(status),
    timeline: [
      {
        entry_id: `${ID}:opened`,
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
        entry_id: `${ID}:v00002`,
        at: NOW,
        entry_kind: "note",
        actor_id: STEWARD,
        status_from: null,
        status_to: null,
        ref: null,
        repeat_count: null,
        note: MARKUP_NOTE,
      },
    ],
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

let activeFetch: typeof fetch = () => Promise.reject(new Error("useApi() was not called"));
const calls: Call[] = [];

function useApi(options: { permissions?: string[]; available?: boolean; status?: string } = {}) {
  calls.length = 0;
  activeFetch = async (input, init) => {
    const url = new URL(typeof input === "string" ? input : (input as Request).url);
    const headers = new Headers(init?.headers);
    const method = init?.method ?? "GET";
    const raw = typeof init?.body === "string" ? init.body : undefined;
    calls.push({
      method,
      path: url.pathname,
      search: url.search,
      ifMatch: headers.get("If-Match"),
      body: raw === undefined ? undefined : JSON.parse(raw),
    });
    if (url.pathname === "/api/v1/me/access") {
      return json({ roles: [], permissions: options.permissions ?? ["data.read"] });
    }
    if (url.pathname === "/api/v1/incidents") {
      const off = options.available === false;
      return json({
        available: !off,
        unavailable_reason: off ? "setting_off" : null,
        items: off ? [] : [incident()],
        truncated: false,
      });
    }
    if (url.pathname === `/api/v1/incidents/${ID}`) return json(detail(options.status));
    if (url.pathname.startsWith(`/api/v1/incidents/${ID}/`)) return json(incident("acknowledged"));
    if (url.pathname === "/api/v1/admin/alert-rules" && method === "GET") {
      return json({
        available: true,
        items: [
          {
            alert_rule_id: "violations",
            version: 1,
            etag: '"r-1"',
            domain_id: DOMAIN,
            display_name: "High policy violations",
            source: "policy_violation",
            conditions: { min_severity: "high", count_threshold: 1, window_minutes: 60 },
            on_match: "notify_and_open_incident",
            enabled: true,
            severity: "high",
            cooldown_minutes: 15,
          },
        ],
      });
    }
    if (url.pathname.startsWith("/api/v1/admin/alert-rules")) return json({}, 201);
    throw new Error(`unexpected ${method} ${url.pathname}`);
  };
}

function msal(): IPublicClientApplication {
  const acc: AccountInfo = {
    homeAccountId: "home-incidents",
    environment: "login.example.invalid",
    tenantId: "test-tenant",
    username: "someone@example.invalid",
    localAccountId: "local",
    name: "Test User",
    idTokenClaims: { roles: ["Steward"] },
  };
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  return {
    ...base,
    getAllAccounts: () => [acc],
    getActiveAccount: () => acc,
  } as unknown as IPublicClientApplication;
}

function renderAt(element: React.ReactElement, path: string) {
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl: (input, init) => activeFetch(input, init),
    maxRetries: 0,
  });
  return render(
    <MsalProvider instance={msal()}>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>
      </QueryProvider>
    </MsalProvider>,
  );
}

const LIST = `/incidents?domain_id=${encodeURIComponent(DOMAIN)}`;
const DETAIL = `/incidents/detail?domain_id=${encodeURIComponent(DOMAIN)}&incident_id=${ID}`;

describe("wording", () => {
  it("the page intros are one sentence", () => {
    for (const text of [STRINGS.pageSummary, STRINGS.detailSummary, STRINGS.rulesSummary]) {
      expect(text.length).toBeLessThanOrEqual(160);
      expect(/[.!?]\s+\S/.test(text)).toBe(false);
    }
  });
});

describe("incident list", () => {
  it("lists incidents with status and severity as words and links to the detail", async () => {
    useApi();
    renderAt(<IncidentsPage />, LIST);
    const row = await screen.findByTestId("incident-row");
    expect(row.textContent).toContain("Open");
    expect(row.textContent).toContain("High");
    const link = screen.getByText("Policy violation alert (rule violations)");
    expect(link.closest("a")?.getAttribute("href")).toContain("/incidents/detail?");
    const listCall = calls.find((c) => c.path === "/api/v1/incidents");
    expect(listCall?.search).toContain(`domain=${encodeURIComponent(DOMAIN)}`);
  });

  it("sends the chosen filters to the API", async () => {
    useApi();
    renderAt(<IncidentsPage />, LIST);
    await screen.findByTestId("incident-row");
    fireEvent.change(screen.getByTestId("filter-status"), { target: { value: "resolved" } });
    await waitFor(() => expect(calls.some((c) => c.search.includes("status=resolved"))).toBe(true));
  });

  it("shows a not-enabled state when incidents are off", async () => {
    useApi({ available: false });
    renderAt(<IncidentsPage />, LIST);
    expect(await screen.findByTestId("incidents-off")).toBeTruthy();
  });
});

describe("incident detail", () => {
  it("renders evidence, the timeline and a comment as plain text for a reader", async () => {
    useApi();
    renderAt(<IncidentDetailPage />, DETAIL);
    await screen.findByTestId("incident-detail");
    expect(screen.getByTestId("incident-evidence").textContent).toContain("violation-1");
    const entries = screen.getAllByTestId("timeline-entry");
    expect(entries).toHaveLength(2);
    expect(entries[1]?.textContent).toContain(MARKUP_NOTE);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.queryByTestId("incident-acknowledge")).toBeNull();
    expect(screen.getByText(STRINGS.readOnly)).toBeTruthy();
    expect(screen.getByTestId("incident-map-link").getAttribute("href")).toContain("/map?");
  });

  it("a steward acknowledges with If-Match", async () => {
    useApi({ permissions: ["data.read", "incident.manage"] });
    renderAt(<IncidentDetailPage />, DETAIL);
    const button = await screen.findByTestId("incident-acknowledge");
    fireEvent.click(button);
    await waitFor(() =>
      expect(calls.some((c) => c.path.endsWith("/acknowledge") && c.method === "POST")).toBe(true),
    );
    const call = calls.find((c) => c.path.endsWith("/acknowledge"));
    expect(call?.ifMatch).toBe('"e-1"');
  });

  it("a resolved incident offers only reopen", async () => {
    useApi({ permissions: ["data.read", "incident.manage"], status: "resolved" });
    renderAt(<IncidentDetailPage />, DETAIL);
    expect(await screen.findByTestId("incident-reopen")).toBeTruthy();
    expect(screen.queryByTestId("incident-acknowledge")).toBeNull();
    expect(screen.queryByTestId("comment-form")).toBeNull();
  });
});

describe("alert rules", () => {
  it("lists rules and disables one with its ETag", async () => {
    useApi();
    renderAt(<AlertRulesPage />, `/incidents/rules?domain_id=${encodeURIComponent(DOMAIN)}`);
    const row = await screen.findByTestId("alert-rule-row");
    expect(row.textContent).toContain("Enabled");
    fireEvent.click(screen.getByRole("button", { name: "Disable High policy violations" }));
    await waitFor(() =>
      expect(calls.some((c) => c.path.endsWith("/violations/disable"))).toBe(true),
    );
    expect(calls.find((c) => c.path.endsWith("/disable"))?.ifMatch).toBe('"r-1"');
  });
});
