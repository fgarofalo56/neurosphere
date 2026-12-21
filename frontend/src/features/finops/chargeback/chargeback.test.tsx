import type { IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { createStubMsalInstance } from "../../../../tests/e2e-support/stubMsal";
import { ChargebackPage, amountText, orderRows } from "./ChargebackPage";
import { windowDates } from "./data";
import { CHARGEBACK_STRINGS as S } from "./strings";
import * as strings from "./strings";
import type { ChargebackResponse, CostCenterRow } from "./types";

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

function row(name: string | null, over: Partial<CostCenterRow> = {}): CostCenterRow {
  return {
    cost_center: name,
    unallocated: name === null,
    estimated_amount: "10.000000000000",
    estimated_entry_count: 2,
    invoiced_amount: null,
    invoiced_entry_count: 0,
    entry_count: 2,
    known_count: 2,
    unresolved_count: 0,
    unknown_count: 0,
    coverage: 1,
    complete: true,
    conflicting_or_missing_count: name === null ? 2 : null,
    ...over,
  };
}

function report(over: Partial<ChargebackResponse> = {}): ChargebackResponse {
  return {
    domain_id: DOMAIN,
    generated_at: "2026-12-21T09:00:00Z",
    mode: "showback",
    currency: "USD",
    basis: "Showback: every ledger entry of the domain in the window.",
    window_start: "2026-11-22T00:00:00Z",
    window_end: "2026-12-22T00:00:00Z",
    rows: [
      row("cc-100"),
      row("cc-200", { estimated_amount: null, complete: false, known_count: 1 }),
      row(null),
    ],
    totals: row(null, {
      unallocated: false,
      conflicting_or_missing_count: null,
      entry_count: 6,
      known_count: 5,
      complete: false,
    }),
    allocation_coverage: 0.5,
    pending_invoice: null,
    other_currencies: {},
    unallocated_note: "note",
    scanned: 6,
    cap: 50000,
    truncated: false,
    complete: false,
    agents: {
      available: true,
      reason: null,
      basis: "Usage per agent; cost is not available per agent.",
      window_start: "2026-11-22T00:00:00Z",
      window_end: "2026-12-22T00:00:00Z",
      rows: [
        {
          agent_id: "commercial:test:foundry:agent:bot",
          event_count: 5,
          input_tokens: null,
          output_tokens: 7,
          cost: null,
        },
      ],
      truncated: false,
    },
    ...over,
  };
}

const json = (b: unknown, status = 200): Response =>
  new Response(JSON.stringify(b), {
    status,
    headers: { "content-type": status < 300 ? "application/json" : "application/problem+json" },
  });

function renderPage(
  fetchImpl: typeof fetch,
  url = `/finops/chargeback?domain_id=${encodeURIComponent(DOMAIN)}`,
): void {
  const instance = createStubMsalInstance() as unknown as IPublicClientApplication;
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
          <ChargebackPage />
        </MemoryRouter>
      </QueryProvider>
    </MsalProvider>,
  );
}

function serve(body: ChargebackResponse | null, status = 200): typeof fetch {
  return vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/v1/finops/chargeback/")) {
      return Promise.resolve(json(body ?? { title: "Forbidden", status }, status));
    }
    return Promise.resolve(json({}));
  }) as unknown as typeof fetch;
}

describe("chargeback strings", () => {
  it("keep the page intro to one sentence and never grade or promise", () => {
    expect(S.pageSummary.match(/[.!?](?=\s+[A-Z])/g) ?? []).toHaveLength(0);
    expect(S.pageSummary.length).toBeLessThanOrEqual(160);
    const text = JSON.stringify(strings);
    expect(text).not.toMatch(/\b(healthy|on track|passed|savings|compliant)\b/i);
  });
});

describe("chargeback helpers", () => {
  it("never shows unknown money as zero", () => {
    expect(amountText(null, 3, "USD")).toBe("unknown");
    expect(amountText(null, 0, "USD")).toBe("none");
    expect(amountText("0.000000000000", 1, "USD")).toContain("0.00");
  });

  it("lists unallocated first only when it is over a tenth of the known amount", () => {
    const rows = report().rows;
    expect(orderRows(report({ allocation_coverage: 0.5 }))[0]?.unallocated).toBe(true);
    expect(orderRows(report({ allocation_coverage: 0.95, rows }))[0]?.unallocated).toBe(false);
    expect(orderRows(report({ allocation_coverage: null, rows }))[0]?.unallocated).toBe(false);
  });

  it("builds an inclusive UTC window", () => {
    expect(windowDates(new Date("2026-12-21T23:30:00Z"), 30)).toEqual({
      from: "2026-11-22",
      to: "2026-12-21",
    });
  });
});

describe("ChargebackPage", () => {
  it("shows rows, the coverage figure, the unallocated row first and the by-agent table", async () => {
    renderPage(serve(report()));
    const rows = await screen.findAllByTestId("cost-center-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]?.textContent).toContain(S.table.unallocated);
    expect(screen.getByTestId("unallocated-first")).toBeTruthy();
    expect(screen.getByTestId("allocation-coverage").textContent).toContain("50%");
    expect(screen.getByTestId("chargeback-totals").textContent).toContain(S.incomplete);
    expect(screen.getByTestId("agents-basis").textContent).toContain("not available per agent");
    const agent = screen.getAllByTestId("agent-row")[0];
    expect(agent?.textContent).toContain(S.agents.costNone);
    expect(agent?.textContent).toContain(S.unknown); // unknown tokens, never 0
    const slots = Array.from(document.querySelectorAll('[data-slot="entity-id"]')).map(
      (el) => el.textContent,
    );
    expect(slots).toContain("commercial:test:foundry:agent:bot");
  });

  it("says not measurable instead of 0 when no amount is known", async () => {
    renderPage(serve(report({ allocation_coverage: null })));
    expect((await screen.findByTestId("allocation-coverage")).textContent).toBe(S.coverage.none);
  });

  it("shows the pending invoice block and the partial-result notice", async () => {
    renderPage(
      serve(
        report({
          mode: "chargeback",
          truncated: true,
          pending_invoice: {
            entry_count: 4,
            estimated_entry_count: 3,
            estimated_amount: "12.000000000000",
            period_open_count: 1,
            period_unknown_count: 0,
            no_amount_count: 0,
          },
        }),
      ),
      `/finops/chargeback?domain_id=${encodeURIComponent(DOMAIN)}&mode=chargeback`,
    );
    expect((await screen.findByTestId("pending-invoice")).textContent).toContain("4 entries");
    expect(screen.getByTestId("chargeback-truncated").textContent).toContain("Partial result");
  });

  it("asks the API with the derived window, mode and currency, never a customer", async () => {
    const fetchImpl = serve(report());
    renderPage(
      fetchImpl,
      `/finops/chargeback?domain_id=${encodeURIComponent(DOMAIN)}&days=90&currency=EUR&mode=chargeback`,
    );
    await screen.findAllByTestId("cost-center-row");
    const calls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls.map((c) =>
      String(c[0]),
    );
    const call = calls.find((u) => u.includes("/cost-centers")) ?? "";
    expect(call).toContain("currency=EUR");
    expect(call).toContain("mode=chargeback");
    expect(call).toMatch(/from=\d{4}-\d{2}-\d{2}/);
    expect(call).not.toContain("customer");
  });

  it("shows the no-access state on a 403 and no figures", async () => {
    renderPage(serve(null, 403));
    expect(await screen.findByTestId("forbidden-state")).toBeTruthy();
    await waitFor(() => expect(screen.queryAllByTestId("cost-center-row")).toHaveLength(0));
  });

  it("asks for a domain first", () => {
    renderPage(serve(report()), "/finops/chargeback");
    expect(screen.getByTestId("domain-required")).toBeTruthy();
  });
});
