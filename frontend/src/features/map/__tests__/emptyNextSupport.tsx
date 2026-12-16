/**
 * Test support for the "every empty state names its next step" tests of the agents-and-map
 * family (PRP-142 item 8). Imported by tests only. It renders routes against a fake API in which
 * the sources are not connected, so the source-aware empty state is in its resolved form.
 */
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router";
import { vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";

const SOURCES_NOT_CONNECTED = {
  sources: [
    { source: "foundry", state: "not_connected", last_success_at: null, available: true },
    { source: "apim_gateway", state: "not_connected", last_success_at: null, available: true },
    { source: "billing", state: "not_connected", last_success_at: null, available: true },
    {
      source: "azure_monitor_telemetry",
      state: "not_connected",
      last_success_at: null,
      available: true,
    },
  ],
};

/** Answer for one request; `undefined` falls through to an empty object. */
export type EmptyNextHandler = (url: URL) => unknown;

export function renderWithFakeApi(
  routes: RouteObject[],
  path: string,
  handler: EmptyNextHandler,
): void {
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const url = new URL(String(input));
    const body =
      url.pathname === "/api/v1/sources/status" ? SOURCES_NOT_CONNECTED : (handler(url) ?? {});
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
}

/** A viewport answer with no nodes. */
export function emptyViewport(domainId: string): unknown {
  return {
    domain_id: domainId,
    nodes: [],
    edges: [],
    truncated: false,
    truncation_reason: null,
    next_cursor: null,
    coverage: { state: "complete", lag_seconds: null, as_of: null },
  };
}
