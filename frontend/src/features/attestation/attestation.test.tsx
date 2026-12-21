import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { CampaignDetailPage } from "./CampaignDetailPage";
import { CampaignsPage } from "./CampaignsPage";
import { MyAttestationsPage } from "./MyAttestationsPage";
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
const NOW = "2026-12-01T09:00:00Z";
const CAMPAIGN = "q1-agents";
const OVERDUE_ID = `att-${"1".repeat(32)}`;
const ATTESTED_ID = `att-${"2".repeat(32)}`;
const SUBJECT = "commercial:test:foundry:agent:claims-bot";
const PERSON = `commercial:test:entra:person:p-${"2".repeat(64)}`;

function campaign(status = "active") {
  return {
    campaign_id: CAMPAIGN,
    domain_id: DOMAIN,
    title: "Quarterly agent review",
    attestation_kind: "agent_attestation",
    tags: [],
    first_due_at: "2026-12-20T00:00:00Z",
    cadence_days: null,
    reminder_offsets_days: [7, 1],
    escalation_days: 7,
    valid_for_days: 365,
    status,
    version: 1,
    created_at: NOW,
    updated_at: NOW,
    activated_at: null,
    closed_at: null,
    etag: '"c-1"',
  };
}

function obligation(id: string, status: string) {
  const attested = status === "attested";
  return {
    attestation_id: id,
    canonical_id: `commercial:test:neurosphere:attestation:${id}`,
    campaign_id: CAMPAIGN,
    domain_id: DOMAIN,
    subject_id: SUBJECT,
    attestation_kind: "agent_attestation",
    cycle: 1,
    status,
    statement_code: attested ? "still_owned" : null,
    due_at: "2026-12-20T00:00:00Z",
    attested_by: attested ? PERSON : null,
    attested_at: attested ? NOW : null,
    evidence_ids: [],
    corrects: null,
    overdue_at: null,
    waived_at: null,
    review_item_id: null,
    review_state: null,
    is_mine: true,
    curator_attests: false,
    owner_count: 1,
    etag: `"o-${id.slice(4, 6)}"`,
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

function useApi(options: { permissions?: string[]; available?: boolean } = {}) {
  calls.length = 0;
  const base = `/api/v1/catalog/attestations/domains/${encodeURIComponent(DOMAIN)}`;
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
    const off = options.available === false;
    if (url.pathname === `${base}/campaigns` && method === "GET") {
      return json({
        available: !off,
        unavailable_reason: off ? "setting_off" : null,
        items: off ? [] : [campaign()],
        truncated: false,
      });
    }
    if (url.pathname === `${base}/campaigns` && method === "POST")
      return json(campaign("draft"), 201);
    if (url.pathname === `${base}/campaigns/${CAMPAIGN}`) return json(campaign());
    if (url.pathname.startsWith(`${base}/campaigns/${CAMPAIGN}/evidence`)) {
      return json({
        campaign_id: CAMPAIGN,
        counts: { pending: 0, attested: 1, overdue: 1, waived: 0 },
        total: 2,
        truncated: false,
        generated_at: NOW,
        sha256: `sha256:${"a".repeat(64)}`,
      });
    }
    if (url.pathname.startsWith(`${base}/campaigns/${CAMPAIGN}/`)) return json(campaign("closed"));
    if (url.pathname === `${base}/obligations`) {
      return json({
        available: !off,
        unavailable_reason: off ? "setting_off" : null,
        items: off ? [] : [obligation(OVERDUE_ID, "overdue"), obligation(ATTESTED_ID, "attested")],
        truncated: false,
      });
    }
    if (url.pathname.endsWith("/attest")) return json(obligation(OVERDUE_ID, "attested"));
    throw new Error(`unexpected ${method} ${url.pathname}`);
  };
}

function msal(): IPublicClientApplication {
  const acc: AccountInfo = {
    homeAccountId: "home-attestation",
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

const domainQuery = `domain_id=${encodeURIComponent(DOMAIN)}`;
const MINE = `/attestations?${domainQuery}`;
const LIST = `/attestations/campaigns?${domainQuery}`;
const DETAIL = `/attestations/campaigns/detail?${domainQuery}&campaign=${CAMPAIGN}`;

describe("wording", () => {
  it("the page intros are one sentence", () => {
    for (const text of [STRINGS.mineSummary, STRINGS.campaignsSummary, STRINGS.detailSummary]) {
      expect(text.length).toBeLessThanOrEqual(160);
      expect(/[.!?]\s+\S/.test(text)).toBe(false);
    }
  });

  it("no string claims compliance, certification or authorization", () => {
    const text = JSON.stringify(STRINGS).toLowerCase();
    for (const word of ["compliant", "certified", "authorized", "approved by"]) {
      expect(text).not.toContain(word);
    }
  });
});

describe("my attestations", () => {
  it("lists the caller's obligations with status words and asks only for mine", async () => {
    useApi();
    renderAt(<MyAttestationsPage />, MINE);
    const rows = await screen.findAllByTestId("attestation-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]?.textContent).toContain("Overdue");
    expect(rows[1]?.textContent).toContain("Attested");
    const listCall = calls.find((c) => c.path.endsWith("/obligations"));
    expect(listCall?.search).toContain("mine=true");
  });

  it("records a statement with the obligation's ETag", async () => {
    useApi();
    renderAt(<MyAttestationsPage />, MINE);
    const buttons = await screen.findAllByTestId("open-attest");
    fireEvent.click(buttons[0] as HTMLElement);
    fireEvent.change(await screen.findByTestId("statement-select"), {
      target: { value: "config_reviewed" },
    });
    fireEvent.click(screen.getByRole("button", { name: STRINGS.confirm }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/attest"))).toBe(true));
    const call = calls.find((c) => c.path.endsWith("/attest"));
    expect(call?.method).toBe("POST");
    expect(call?.ifMatch).toBe('"o-11"');
    expect(call?.body).toEqual({ statement_code: "config_reviewed", correct: false });
  });

  it("an attested record is only corrected, never edited", async () => {
    useApi();
    renderAt(<MyAttestationsPage />, MINE);
    const buttons = await screen.findAllByTestId("open-attest");
    expect(buttons[1]?.textContent).toBe(STRINGS.correct);
    fireEvent.click(buttons[1] as HTMLElement);
    expect(await screen.findByText(STRINGS.sealedNote)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: STRINGS.confirmCorrect }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/attest"))).toBe(true));
    expect(
      (calls.find((c) => c.path.endsWith("/attest"))?.body as { correct: boolean }).correct,
    ).toBe(true);
  });

  it("shows a not-enabled state when attestations are off", async () => {
    useApi({ available: false });
    renderAt(<MyAttestationsPage />, MINE);
    expect(await screen.findByTestId("attestation-off")).toBeTruthy();
  });
});

describe("campaigns", () => {
  it("lists campaigns with a link to the detail and no create form for a reader", async () => {
    useApi();
    renderAt(<CampaignsPage />, LIST);
    const row = await screen.findByTestId("campaign-row");
    expect(row.textContent).toContain("Active");
    const link = screen.getByText("Quarterly agent review");
    expect(link.closest("a")?.getAttribute("href")).toContain("/attestations/campaigns/detail?");
    expect(screen.queryByTestId("create-campaign-form")).toBeNull();
  });

  it("a steward creates a draft campaign", async () => {
    useApi({ permissions: ["data.read", "attestation.manage"] });
    renderAt(<CampaignsPage />, LIST);
    await screen.findByTestId("campaign-row");
    const form = await screen.findByTestId("create-campaign-form");
    const inputs = form.querySelectorAll("input");
    fireEvent.change(inputs[0] as HTMLElement, { target: { value: "q2" } });
    fireEvent.change(inputs[1] as HTMLElement, { target: { value: "Second review" } });
    fireEvent.change(inputs[2] as HTMLElement, { target: { value: "2027-01-31" } });
    fireEvent.click(screen.getByRole("button", { name: STRINGS.create.submit }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/campaigns"))).toBe(true),
    );
    const body = calls.find((c) => c.method === "POST")?.body as Record<string, unknown>;
    expect(body.campaign_id).toBe("q2");
    expect(body.first_due_at).toBe("2027-01-31T00:00:00Z");
    expect(body.reminder_offsets_days).toEqual([7, 1]);
  });
});

describe("campaign detail", () => {
  it("shows counts by status with overdue first, and no controls for a reader", async () => {
    useApi();
    renderAt(<CampaignDetailPage />, DETAIL);
    await screen.findByTestId("campaign-detail");
    const rows = await screen.findAllByTestId("obligation-row");
    expect(rows[0]?.textContent).toContain("Overdue");
    expect(screen.getByTestId("status-counts").textContent).toContain("Overdue: 1");
    expect(screen.queryByTestId("campaign-close")).toBeNull();
    expect(screen.getByText(STRINGS.readOnly)).toBeTruthy();
    expect(screen.queryByTestId("evidence")).toBeNull();
  });

  it("a steward closes the campaign with If-Match; an auditor sees the evidence digest", async () => {
    useApi({ permissions: ["data.read", "attestation.manage", "evidence.read"] });
    renderAt(<CampaignDetailPage />, DETAIL);
    fireEvent.click(await screen.findByTestId("campaign-close"));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/close"))).toBe(true));
    expect(calls.find((c) => c.path.endsWith("/close"))?.ifMatch).toBe('"c-1"');
    expect((await screen.findByTestId("evidence")).textContent).toContain("sha256:");
  });

  it("asks for a campaign when none is named", () => {
    useApi();
    renderAt(<CampaignDetailPage />, `/attestations/campaigns/detail?${domainQuery}`);
    expect(screen.getByText(STRINGS.missingCampaign)).toBeTruthy();
  });
});
