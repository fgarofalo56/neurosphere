import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { CardPage } from "./CardPage";
import { DISCLAIMER, SOURCE_LABELS, STRINGS } from "./strings";
import * as strings from "./strings";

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

describe("card strings", () => {
  it("never say safe, compliant or certified outside the disclaimer", () => {
    const text = JSON.stringify(strings).replace(DISCLAIMER, "");
    expect(text).not.toMatch(
      /\b(safe|safely|unsafe|compliant|certified|certification|guaranteed)\b/i,
    );
  });

  it("carry the recorded-not-assessed line", () => {
    expect(STRINGS.disclaimer).toBe(DISCLAIMER);
    expect(DISCLAIMER).toContain("lists recorded facts");
    expect(DISCLAIMER).toContain("does not assess, certify or guarantee");
  });

  it("keep the page top to one sentence", () => {
    expect(STRINGS.pageSummary.match(/[.!?](?=\s+[A-Z])/g) ?? []).toHaveLength(0);
    expect(SOURCE_LABELS["not_recorded"]).toBe("Not recorded");
  });
});

const API = "http://api.test";
const DOMAIN = "commercial:test:catalog:domain:finance";
const SUBJECT = "commercial:test:foundry:agent_version:bot/v1";
const PERSON = `commercial:test:entra:person:p-${"1".repeat(64)}`;
const NOW = "2026-12-01T09:00:00Z";

const record = {
  record_id: "sr-1",
  subject_id: SUBJECT,
  method: "red_team_automated",
  origin: "imported",
  tool_ref: "tool",
  attack_categories: ["jailbreak"],
  performed_at: "2026-11-30T10:00:00Z",
  performed_by: null,
  findings_by_severity: { critical: 0, high: 2, medium: null, low: null, info: null },
  passed: null,
  evidence_refs: ["artifact-1"],
  imported_artifact_sha256: null,
  dataset: { dataset_id: "suite", dataset_version: "1" },
  recorded_by: PERSON,
  recorded_at: NOW,
};

const card = {
  card_id: "card-1",
  card_kind: "agent_card",
  subject_id: SUBJECT,
  generated_at: NOW,
  fields: [
    { field_id: "version_label", value: "v1", source_kind: "catalog", source_ref: SUBJECT },
    { field_id: "intended_use", value: null, source_kind: "not_recorded", source_ref: null },
    {
      field_id: "models",
      value: "commercial:test:foundry:model_deployment:m1",
      source_kind: "catalog",
      source_ref: SUBJECT,
    },
  ],
  export_sha256: "ab".repeat(32),
  scope_note: "source_scope_limited",
  template_version: "1",
  disclaimer: DISCLAIMER,
  labels: { version_label: "Version label", intended_use: "Intended use", models: "Models" },
  customer_authored: ["intended_use"],
  safety_records: [record],
  safety_truncated: false,
};

const json = (b: unknown, status = 200): Response =>
  new Response(JSON.stringify(b), {
    status,
    headers: { "content-type": status < 300 ? "application/json" : "application/problem+json" },
  });

function renderPage(fetchImpl: typeof fetch, url: string): void {
  const instance = createStubMsalInstance() as unknown as IPublicClientApplication;
  const account = { homeAccountId: "a", username: "u" } as AccountInfo;
  void account;
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("token"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <MsalProvider instance={instance}>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[url]}>
          <CardPage />
        </MemoryRouter>
      </QueryProvider>
    </MsalProvider>,
  );
}

const URL_WITH_SUBJECT = `/cards?domain_id=${encodeURIComponent(DOMAIN)}&kind=agent-versions&subject=${encodeURIComponent(SUBJECT)}`;

describe("CardPage", () => {
  it("opens on the form and names the next step when no subject is chosen", async () => {
    const fetchImpl = vi.fn(() => Promise.resolve(json({}))) as unknown as typeof fetch;
    renderPage(fetchImpl, `/cards?domain_id=${encodeURIComponent(DOMAIN)}`);
    expect(await screen.findByTestId("subject-required")).toBeTruthy();
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("shows the disclaimer, a source per field, not recorded rows and the safety table", async () => {
    const fetchImpl = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/cards/domains/")) return Promise.resolve(json(card));
      return Promise.resolve(json({}));
    }) as unknown as typeof fetch;
    renderPage(fetchImpl, URL_WITH_SUBJECT);
    expect((await screen.findByTestId("card-disclaimer")).textContent).toBe(DISCLAIMER);
    const rows = await screen.findAllByTestId("card-row");
    expect(rows).toHaveLength(3);
    expect(screen.getByText(STRINGS.card.scopeNote)).toBeTruthy();
    expect(screen.getAllByText(STRINGS.card.notRecorded).length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getAllByTestId("safety-row")).toHaveLength(1));
    // Unknown counts say "not reported", never 0.
    expect(document.body.textContent).toContain("0, 2, not reported, not reported, not reported");
    // Canonical ids sit in entity-id slots.
    const slots = Array.from(document.querySelectorAll('[data-slot="entity-id"]')).map(
      (el) => el.textContent,
    );
    expect(slots).toContain("commercial:test:foundry:model_deployment:m1");
  });

  it("says so when the card is not found", async () => {
    const fetchImpl = vi.fn(() =>
      Promise.resolve(json({ title: "Not found", status: 404 }, 404)),
    ) as unknown as typeof fetch;
    renderPage(fetchImpl, URL_WITH_SUBJECT);
    expect(await screen.findByTestId("card-not-found")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: STRINGS.form.open }));
  });
});
