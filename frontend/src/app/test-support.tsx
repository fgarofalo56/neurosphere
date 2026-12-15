import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { render } from "@testing-library/react";
import { vi } from "vitest";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { QueryProvider, createApiClient } from "../api/index.js";
import { createStubMsalInstance } from "../../tests/e2e-support/stubMsal";
import { parseRoles, type NsRole } from "../auth/roles";
import { ME_ACCESS_PATH } from "./derivedAccess";
import { DomainProvider, type DomainEntry } from "./domain";
import { createAppRoutes, type AppRoutesOptions } from "./routes";

/** Shared setup for the shell and domain tests (not a test file). */

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

/** Fluent components (MessageBar, Dropdown) need ResizeObserver, which jsdom lacks. */
export function stubResizeObserver(): void {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
}

export function domainEntry(
  id: string,
  name: string,
  source: "catalog" | "derived" = "catalog",
  permissions: readonly string[] = ["data.read"],
): DomainEntry {
  return {
    domain_id: id,
    display_name: name,
    display_name_source: source,
    cloud: "commercial",
    permissions,
  };
}

export function problemResponse(status: number): Response {
  return new Response(JSON.stringify({ status, code: "forbidden" }), {
    status,
    headers: { "content-type": "application/problem+json" },
  });
}

const BACKEND_ROLE_OF: Readonly<Record<NsRole, string>> = {
  Viewer: "viewer",
  Analyst: "analyst",
  Steward: "domain_steward",
  Admin: "admin",
  Auditor: "security_auditor",
};

function requestUrl(input: Parameters<typeof fetch>[0]): string {
  if (typeof input === "string") return input;
  return input instanceof URL ? input.href : input.url;
}

/**
 * Answers `GET /api/v1/me/access` as the server would for an account whose token carries `roles`:
 * the derived roles (permissions stay empty here; tests set domain permissions through
 * `respond`).
 */
function accessResponse(account: AccountInfo): Response {
  const roles = parseRoles(account.idTokenClaims?.["roles"]).map((r) => ({
    role: BACKEND_ROLE_OF[r],
    source: "policy_store",
    mapping_entry_id: null,
    domain_count: 1,
    customer_control: false,
    expires_at: null,
  }));
  const body = { mapping_configured: false, groups_overage: false, permissions: [], roles };
  return new Response(JSON.stringify(body), { status: 200 });
}

export function accountWith(homeAccountId: string, roles: readonly string[]): AccountInfo {
  return {
    homeAccountId,
    environment: "login.example.invalid",
    tenantId: "test-tenant",
    username: "someone@example.invalid",
    localAccountId: "local",
    name: "Test User",
    idTokenClaims: { roles: [...roles] },
  };
}

function msalFor(account: AccountInfo): IPublicClientApplication {
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  return {
    ...base,
    getAllAccounts: () => [account],
    getActiveAccount: () => account,
    logoutRedirect: vi.fn(() => Promise.resolve()),
  } as unknown as IPublicClientApplication;
}

/** Prints the current location so tests can assert the URL. */
export function LocationProbe() {
  const location = useLocation();
  return <p data-testid="location">{`${location.pathname}${location.search}`}</p>;
}

export interface ShellHarness {
  readonly account: AccountInfo;
  /** Answers `GET /api/v1/me/domains`; default lists nothing. */
  readonly respond: () => Response;
  readonly path?: string;
  readonly routes?: AppRoutesOptions;
}

/** Renders the full shell with MSAL stub, query client, domain provider and a memory router. */
export function renderShell(h: ShellHarness) {
  const fetchImpl = vi.fn<typeof fetch>((input) =>
    Promise.resolve(
      requestUrl(input).includes(ME_ACCESS_PATH) ? accessResponse(h.account) : h.respond(),
    ),
  );
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const msal = msalFor(h.account);
  const router = createMemoryRouter(
    createAppRoutes({
      extraRoutes: [{ path: "page", element: <LocationProbe /> }],
      navItems: [
        { to: "/", label: "Home", group: "Overview" },
        { to: "/page", label: "Some page", group: "Quality" },
      ],
      ...h.routes,
    }),
    { initialEntries: [h.path ?? "/page"] },
  );
  const view = render(
    <MsalProvider instance={msal}>
      <QueryProvider client={client}>
        <DomainProvider>
          <RouterProvider router={router} />
        </DomainProvider>
      </QueryProvider>
    </MsalProvider>,
  );
  return { ...view, router, fetchImpl, msal };
}
