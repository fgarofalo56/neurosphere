import { MsalProvider } from "@azure/msal-react";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation, type RouteObject } from "react-router";
import { vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { AppThemeProvider } from "../../design-system";
import { DomainProvider, type DomainEntry } from "../domain";
import type { NavItem } from "../navigation";
import { createAppRoutes } from "../routes";
import { accountWith } from "../test-support";

/** Shared setup for the PRP-142 layout tests (not a test file). */

export const HARNESS_NAV: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/page", label: "Some page", group: "Quality" },
  { to: "/secret", label: "Secret page", group: "Admin", permission: "config.manage" },
];

export function harnessDomain(id: string, name: string): DomainEntry {
  return {
    domain_id: id,
    display_name: name,
    display_name_source: "catalog",
    cloud: "commercial",
    permissions: ["data.read"],
  };
}

/** Prints the current location so tests can assert the URL is kept. */
export function HarnessLocation() {
  const location = useLocation();
  return <p data-testid="harness-location">{`${location.pathname}${location.search}`}</p>;
}

function requestUrl(input: Parameters<typeof fetch>[0]): string {
  if (typeof input === "string") return input;
  return input instanceof URL ? input.href : input.url;
}

export interface LayoutHarness {
  readonly path?: string;
  readonly domains?: readonly DomainEntry[];
  /** Replaces the whole route tree (for rendering one module's shell directly). */
  readonly routeTree?: RouteObject[];
}

/**
 * Renders the routes inside the real provider stack, AppThemeProvider included, so the active
 * layout comes from the theme store exactly as in the app.
 */
export function renderLayoutApp(h: LayoutHarness = {}) {
  const domains = h.domains ?? [harnessDomain("d:1", "One")];
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const { pathname } = new URL(requestUrl(input));
    if (pathname === "/api/v1/me/domains") {
      return Promise.resolve(new Response(JSON.stringify({ items: domains }), { status: 200 }));
    }
    return Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200 }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const account = accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]);
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  const msal = {
    ...base,
    getAllAccounts: () => [account],
    getActiveAccount: () => account,
  } as unknown as Parameters<typeof MsalProvider>[0]["instance"];
  const routes =
    h.routeTree ??
    createAppRoutes({
      extraRoutes: [{ path: "page", element: <HarnessLocation /> }],
      navItems: HARNESS_NAV,
    });
  const router = createMemoryRouter(routes, { initialEntries: [h.path ?? "/page"] });
  const view = render(
    <AppThemeProvider>
      <MsalProvider instance={msal}>
        <QueryProvider client={client}>
          <DomainProvider>
            <RouterProvider router={router} />
          </DomainProvider>
        </QueryProvider>
      </MsalProvider>
    </AppThemeProvider>,
  );
  return { ...view, router, fetchImpl };
}
