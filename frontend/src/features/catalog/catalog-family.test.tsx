import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { DomainProvider } from "../../app/domain";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { CatalogEntityPage } from "./CatalogEntityPage";
import { CatalogExplorerPage } from "./CatalogExplorerPage";
import { RecertificationsPage } from "./RecertificationsPage";
import { EXPLORER_STRINGS } from "./explorerStrings";
import { STRINGS as PUBLICATION_STRINGS } from "./strings";
import { ACCESS_STRINGS } from "./access/strings";
import { UNDECLARED_STRINGS } from "./undeclared/strings";
import { domainEntitiesPath, entityPath, recertificationsPath } from "./paths";

// PRP-142 item 9: the catalog family leads with names, names its next step in every empty state
// and shows the designed "No access" and "Not enabled" states. Requests are unchanged.

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

// Built at runtime so no scanner mistakes a fixture for a real identifier.
const DOMAIN = ["commercial", "e2e", "sandbox", "domain", "finance"].join(":");
const AGENT = ["commercial", "e2e", "catalog", "agent", "sample-agent"].join(":");
const OWNER = ["commercial", "e2e", "catalog", "owner", "finance-team"].join(":");

const account: AccountInfo = {
  homeAccountId: "home-family",
  environment: "login.example.invalid",
  tenantId: "test-tenant",
  username: "someone@example.invalid",
  localAccountId: "local",
  name: "Test User",
  idTokenClaims: { roles: ["Steward"] },
};

function msal(): IPublicClientApplication {
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  return {
    ...base,
    getAllAccounts: () => [account],
    getActiveAccount: () => account,
  } as unknown as IPublicClientApplication;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}

function problem(status: number, code: string, reason?: string): Response {
  return json(
    {
      type: "about:blank",
      title: code,
      status,
      detail: code,
      instance: "/x",
      code,
      ...(reason === undefined ? {} : { reason }),
      retryable: false,
      correlation_id: "corr-family",
    },
    status,
  );
}

type Routes = Record<string, () => Response>;

function mount(ui: ReactElement, path: string, routes: Routes): void {
  const fetchImpl: typeof fetch = (input, init) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    if (url.pathname === "/api/v1/me/domains") {
      return Promise.resolve(
        json({
          items: [
            {
              domain_id: DOMAIN,
              display_name: "Finance",
              display_name_source: "catalog",
              cloud: "commercial",
              permissions: ["data.read"],
            },
          ],
        }),
      );
    }
    if (url.pathname === "/api/v1/catalog/completeness") {
      return Promise.resolve(problem(404, "not_found"));
    }
    const route = routes[`${init?.method ?? "GET"} ${url.pathname}`];
    if (route === undefined) {
      return Promise.reject(new Error(`unhandled: ${init?.method ?? "GET"} ${url.pathname}`));
    }
    return Promise.resolve(route());
  };
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <MsalProvider instance={msal()}>
      <QueryProvider client={client}>
        <DomainProvider>
          <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
        </DomainProvider>
      </QueryProvider>
    </MsalProvider>,
  );
}

const LIST_PATH = domainEntitiesPath(DOMAIN);
const START = `/catalog?domain_id=${encodeURIComponent(DOMAIN)}`;

function textOutsideIdSlots(root: HTMLElement): string {
  const clone = root.cloneNode(true) as HTMLElement;
  clone.querySelectorAll('[data-slot="entity-id"]').forEach((el) => {
    el.remove();
  });
  return clone.textContent;
}

/** Every empty state on screen has a link, and each link goes to one of the expected routes. */
function expectEveryEmptyStateLinked(expectedHrefs: readonly string[]): void {
  const states = Array.from(document.querySelectorAll('[data-slot="empty-state"]'));
  expect(states.length).toBeGreaterThan(0);
  for (const state of states) {
    const anchor = state.querySelector("a[href]");
    expect(anchor).not.toBeNull();
    expect(expectedHrefs).toContain(anchor?.getAttribute("href"));
  }
}

describe("page tops", () => {
  it("every summary is one sentence of at most 160 characters", () => {
    const summaries = [
      EXPLORER_STRINGS.explorer.description,
      EXPLORER_STRINGS.entity.description,
      EXPLORER_STRINGS.recertifications.description,
      EXPLORER_STRINGS.staleAgents.description,
      PUBLICATION_STRINGS.summary,
      ACCESS_STRINGS.summary,
      UNDECLARED_STRINGS.summary,
    ];
    for (const text of summaries) {
      expect(text.length).toBeLessThanOrEqual(160);
      expect(text.match(/[.!?](\s|$)/g)?.length ?? 0).toBeLessThanOrEqual(1);
    }
  });
});

describe("the explorer leads with names", () => {
  it("shows the name first, the id only in its slot, and links to the entity", async () => {
    mount(<CatalogExplorerPage />, START, {
      [`GET ${LIST_PATH}`]: () =>
        json({
          items: [
            {
              id: AGENT,
              entity_type: "agent",
              domain_id: DOMAIN,
              version: 1,
              etag: "e1",
              lifecycle_status: "active",
              updated_at: "2026-10-20T12:00:00Z",
              display_name: "Sample agent",
            },
            {
              id: OWNER,
              entity_type: "owner",
              domain_id: DOMAIN,
              version: 1,
              etag: "e2",
              lifecycle_status: "active",
              updated_at: "2026-10-20T12:00:00Z",
            },
          ],
          next_cursor: null,
        }),
    });
    const rows = await screen.findAllByTestId("entity-row");
    expect(rows).toHaveLength(2);
    const first = rows[0] as HTMLElement;
    expect(within(first).getByText("Sample agent")).toBeInTheDocument();
    expect(within(first).getByText(AGENT)).toHaveAttribute("data-slot", "entity-id");
    // A missing name is derived from the id, never shown as the raw id.
    const second = rows[1] as HTMLElement;
    expect(within(second).getByText("Finance team")).toBeInTheDocument();
    for (const row of rows) {
      const text = textOutsideIdSlots(row);
      expect(text).not.toContain(AGENT);
      expect(text).not.toContain(OWNER);
    }
    expect(within(first).getByRole("link", { name: "Open Sample agent" })).toHaveAttribute(
      "href",
      `/catalog/entity?entity_id=${encodeURIComponent(AGENT)}`,
    );
  });

  it("shows the designed No access state on a 403", async () => {
    mount(<CatalogExplorerPage />, START, {
      [`GET ${LIST_PATH}`]: () => problem(403, "forbidden"),
    });
    const state = await screen.findByTestId("forbidden-state");
    expect(state).toHaveTextContent("No access");
  });

  it("shows Not enabled with a link to the system settings on a 503 capability error", async () => {
    mount(<CatalogExplorerPage />, START, {
      [`GET ${LIST_PATH}`]: () => problem(503, "dependency_transient", "catalog_unconfigured"),
    });
    const state = await screen.findByTestId("not-enabled-state");
    expect(state).toHaveTextContent("Not enabled");
    expect(within(state).getByRole("link", { name: "Open system settings" })).toHaveAttribute(
      "href",
      "/admin/system",
    );
  });
});

describe("empty states name their next step", () => {
  it("recertifications: nothing due links to the catalog", async () => {
    mount(<RecertificationsPage />, `/catalog/recertifications?domain_id=${DOMAIN}`, {
      [`GET ${recertificationsPath()}`]: () => json({ items: [], next_cursor: null, scanned: 0 }),
    });
    await screen.findByTestId("empty-state");
    expectEveryEmptyStateLinked(["/catalog"]);
    expect(
      screen.getByRole("link", { name: EXPLORER_STRINGS.recertifications.emptyNext }),
    ).toHaveAttribute("href", "/catalog");
  });

  it("entity page without an entity id links back to the catalog", async () => {
    mount(<CatalogEntityPage />, `/catalog/entity?domain_id=${DOMAIN}`, {});
    await screen.findByTestId("entity-required");
    expectEveryEmptyStateLinked(["/catalog"]);
  });

  it("entity page for an unknown entity links back to the catalog", async () => {
    mount(<CatalogEntityPage />, `/catalog/entity?entity_id=${encodeURIComponent(AGENT)}`, {
      [`GET ${entityPath(AGENT)}`]: () => problem(404, "not_found"),
    });
    await waitFor(() => expect(screen.queryByTestId("entity-not-found")).not.toBeNull());
    expectEveryEmptyStateLinked(["/catalog"]);
  });
});
