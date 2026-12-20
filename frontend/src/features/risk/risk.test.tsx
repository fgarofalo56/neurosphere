import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { RiskRegisterPage } from "./RiskRegisterPage";
import { RiskSystemPage } from "./RiskSystemPage";
import { STRINGS, recordedText } from "./strings";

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
const PERSON = `commercial:test:entra:person:p-${"1".repeat(64)}`;
const NOW = "2026-12-01T09:00:00Z";

const determination = {
  determination_id: "rd-1",
  ai_system_id: "claims",
  framework: "internal",
  tier: "high",
  questionnaire_id: "ai-use-v1",
  questionnaire_version: "1",
  answers: [{ question_id: "purpose-documented", answer: "unknown", note: "" }],
  determined_by: PERSON,
  determined_at: NOW,
};

function system(withTier: boolean) {
  return {
    ai_system_id: "claims",
    version: 1,
    domain_id: DOMAIN,
    display_name: "Claims triage",
    member_ids: ["commercial:test:foundry:agent:claims-bot"],
    owner_ids: [],
    intended_use: "Synthetic.",
    state: "draft",
    current_determination_id: withTier ? "rd-1" : null,
    created_at: NOW,
    updated_at: NOW,
    etag: '"e-1"',
    current_determination: withTier ? determination : null,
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
  readonly ifMatch: string | null;
  readonly body: unknown;
}

let activeFetch: typeof fetch = () => Promise.reject(new Error("useApi() was not called"));
const calls: Call[] = [];

function useApi(options: { permissions?: string[]; available?: boolean; tier?: boolean } = {}) {
  calls.length = 0;
  const base = `/api/v1/risk/domains/${encodeURIComponent(DOMAIN)}/systems`;
  activeFetch = async (input, init) => {
    const url = new URL(typeof input === "string" ? input : (input as Request).url);
    const headers = new Headers(init?.headers);
    const method = init?.method ?? "GET";
    const raw = typeof init?.body === "string" ? init.body : undefined;
    calls.push({
      method,
      path: url.pathname,
      ifMatch: headers.get("If-Match"),
      body: raw === undefined ? undefined : JSON.parse(raw),
    });
    if (url.pathname === "/api/v1/me/access") {
      return json({ roles: [], permissions: options.permissions ?? ["risk.read"] });
    }
    if (url.pathname === base && method === "GET") {
      return json({
        available: options.available ?? true,
        unavailable_reason: options.available === false ? "setting_off" : null,
        items: options.available === false ? [] : [system(options.tier ?? true)],
        truncated: false,
      });
    }
    if (url.pathname === base && method === "POST") return json(system(false), 201);
    if (url.pathname === `${base}/claims`) return json(system(options.tier ?? true));
    if (url.pathname === `${base}/claims/determinations` && method === "GET") {
      return json({ items: [determination], truncated: false });
    }
    if (url.pathname === `${base}/claims/determinations`) return json(determination, 201);
    if (url.pathname === `${base}/claims/register`) return json(system(true));
    if (url.pathname === `${base}/claims/assessments`) return json({ items: [], truncated: false });
    if (url.pathname === "/api/v1/risk/questionnaires/ai-use-v1") {
      return json({
        template_id: "ai-use-v1",
        version: "1",
        framework: "internal",
        title: "AI use questionnaire",
        questions: [
          {
            question_id: "purpose-documented",
            topic: "purpose",
            text: "Is the purpose written down?",
            required: true,
          },
        ],
        tiers: ["prohibited", "high", "limited", "minimal", "not_determined"],
      });
    }
    throw new Error(`unexpected ${method} ${url.pathname}`);
  };
}

function msal(): IPublicClientApplication {
  const acc: AccountInfo = {
    homeAccountId: "home-risk",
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

const LIST = `/risk?domain_id=${encodeURIComponent(DOMAIN)}`;
const DETAIL = `/risk/system?domain_id=${encodeURIComponent(DOMAIN)}&system=claims`;

describe("wording rule", () => {
  it("renders a tier only as recorded by a person on a date", () => {
    expect(recordedText("high", PERSON, NOW)).toBe(
      "Recorded as High by p-1111111111… on 2026-12-01",
    );
  });

  it("the page intros are one sentence", () => {
    for (const text of [STRINGS.pageSummary, STRINGS.system.summary]) {
      expect(text.length).toBeLessThanOrEqual(160);
      expect(/[.!?]\s+\S/.test(text)).toBe(false);
    }
  });
});

describe("register page", () => {
  it("lists systems with the recorded tier, who and when", async () => {
    useApi();
    renderAt(<RiskRegisterPage />, LIST);
    const cell = await screen.findByTestId("recorded-tier");
    expect(cell.textContent).toBe(recordedText("high", PERSON, NOW));
    expect(screen.getByText("Claims triage")).toBeTruthy();
    // A reader sees no write form.
    expect(screen.queryByTestId("create-system-form")).toBeNull();
  });

  it("says when no tier was recorded", async () => {
    useApi({ tier: false });
    renderAt(<RiskRegisterPage />, LIST);
    expect((await screen.findByTestId("recorded-tier")).textContent).toBe(STRINGS.noTier);
  });

  it("shows a not-enabled state when the register is off", async () => {
    useApi({ available: false });
    renderAt(<RiskRegisterPage />, LIST);
    expect(await screen.findByTestId("risk-off")).toBeTruthy();
  });

  it("a manager adds a draft with the member ids, one per line", async () => {
    useApi({ permissions: ["risk.read", "risk.manage"] });
    renderAt(<RiskRegisterPage />, LIST);
    const form = await screen.findByTestId("create-system-form");
    const inputs = form.querySelectorAll("input");
    const areas = form.querySelectorAll("textarea");
    fireEvent.change(inputs[0] as Element, { target: { value: "fraud" } });
    fireEvent.change(inputs[1] as Element, { target: { value: "Fraud review" } });
    fireEvent.change(areas[0] as Element, {
      target: { value: "commercial:test:foundry:agent:a\ncommercial:test:foundry:agent:b\n" },
    });
    fireEvent.click(screen.getByRole("button", { name: STRINGS.create.submit }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({
      ai_system_id: "fraud",
      display_name: "Fraud review",
      member_ids: ["commercial:test:foundry:agent:a", "commercial:test:foundry:agent:b"],
      intended_use: "",
    });
  });
});

describe("system page", () => {
  it("shows the recorded tier and the history", async () => {
    useApi();
    renderAt(<RiskSystemPage />, DETAIL);
    expect((await screen.findAllByText(recordedText("high", PERSON, NOW))).length).toBeGreaterThan(
      0,
    );
    expect(screen.getByTestId("members").textContent).toContain("claims-bot");
  });

  it("register sends If-Match with the system's ETag", async () => {
    useApi({ permissions: ["risk.read", "risk.manage"] });
    renderAt(<RiskSystemPage />, DETAIL);
    fireEvent.click(await screen.findByRole("button", { name: STRINGS.system.register }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/register"))).toBe(true));
    expect(calls.find((c) => c.path.endsWith("/register"))?.ifMatch).toBe('"e-1"');
  });

  it("a determination is sent with the answers and the tier the person chose", async () => {
    useApi({ permissions: ["risk.read", "risk.manage"] });
    renderAt(<RiskSystemPage />, DETAIL);
    const answer = await screen.findByTestId("answer-purpose-documented");
    fireEvent.change(answer, { target: { value: "unknown" } });
    fireEvent.change(screen.getByTestId("tier-select"), { target: { value: "limited" } });
    fireEvent.click(screen.getByRole("button", { name: STRINGS.questionnaire.submit }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/determinations"))).toBe(
        true,
      ),
    );
    const post = calls.find((c) => c.method === "POST" && c.path.endsWith("/determinations"));
    expect(post?.ifMatch).toBe('"e-1"');
    expect(post?.body).toEqual({
      tier: "limited",
      questionnaire_id: "ai-use-v1",
      questionnaire_version: "1",
      answers: [{ question_id: "purpose-documented", answer: "unknown" }],
    });
  });
});
