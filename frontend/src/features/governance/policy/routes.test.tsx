import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api";
import { governancePolicyNavItems, governancePolicyRoutes } from "./routes";

// SYNTHETIC fixtures only. Without a selected domain every page renders its own title and an
// empty state, so each route is proven to reach its page without any API data.

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

function renderAt(path: string): void {
  const fetchImpl = vi.fn<typeof fetch>(() =>
    Promise.resolve(
      new Response(JSON.stringify({ items: [], next_cursor: null }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    ),
  );
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    governancePolicyRoutes.map((r) => ({ ...r, path: `/${r.path ?? ""}` })),
    { initialEntries: [path] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
}

describe("governance policy routes", () => {
  it.each([
    ["/governance/policies", "Policies"],
    ["/governance/policy", "Policy"],
    ["/governance/policy/edit", "New policy"],
    ["/governance/violations", "Policy violations"],
    ["/governance/violation", "Policy violation"],
    ["/governance/exceptions", "Policy exceptions"],
  ])("%s renders its page", async (path, title) => {
    renderAt(path);
    expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
  });

  it("registers exactly the six app routes", () => {
    expect(governancePolicyRoutes.map((r) => r.path)).toEqual([
      "governance/policies",
      "governance/policy",
      "governance/policy/edit",
      "governance/violations",
      "governance/violation",
      "governance/exceptions",
    ]);
  });

  it("offers three navigation items gated by govpolicy.read (issue 540)", () => {
    const items = governancePolicyNavItems();
    expect(items.map((i) => [i.label, i.to])).toEqual([
      ["Policies", "/governance/policies"],
      ["Violations", "/governance/violations"],
      ["Policy exceptions", "/governance/exceptions"],
    ]);
    for (const item of items) {
      expect(item.permission).toBe("govpolicy.read");
      expect(item.roles).toBeUndefined();
    }
  });
});
