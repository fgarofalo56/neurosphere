import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createAppRoutes } from "../../app/routes";
import { NS_ROLES } from "../../auth/roles";
import { WORKSPACES, probePath } from "./personas";
import { workspaceNavItems, workspaceRoutes } from "./routes";

/**
 * PRP-142 item 12: these tests exercise the shared chrome and the one navigation model
 * (AllPagesNav, skip link, sandbox entry, domain handling) through the contract shell, which
 * draws the navigation inline. Each layout's own drawing (rail, top bar and sheet, task rail) is
 * covered by its tests under `layouts/<id>/` and by the browser specs.
 */
vi.mock("../../app/layouts/briefing", async () => {
  const { contractBriefingMock } = await import("../../app/contractShellMock");
  return contractBriefingMock();
});

// jsdom has no ResizeObserver, which Fluent MessageBar uses.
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
});

function setup(path: string, status: number, roles: Parameters<typeof workspaceNavItems>[0]) {
  const fetchImpl = vi.fn<typeof fetch>(() =>
    Promise.resolve(
      status === 200
        ? new Response(JSON.stringify({ ok: true }), { status })
        : new Response(JSON.stringify({ status }), { status }),
    ),
  );
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    createAppRoutes({ extraRoutes: workspaceRoutes, navItems: workspaceNavItems(roles) }),
    { initialEntries: [path] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return fetchImpl;
}

function calledUrls(fetchImpl: { mock: { calls: unknown[][] } }): string[] {
  return fetchImpl.mock.calls.map((call) => String(call[0]));
}

describe("workspace routes", () => {
  it.each(WORKSPACES)("renders the $label route and probes the API", async (def) => {
    const fetchImpl = setup(def.path, 200, NS_ROLES);
    if (def.persona === "Admin") {
      // PRP-53: the Admin persona gets the console landing, not the placeholder.
      await screen.findByTestId("admin-areas");
      expect(screen.queryByTestId("workspace-pages")).toBeNull();
    } else {
      await screen.findByTestId("workspace-pages");
    }
    expect(screen.getByRole("heading", { name: `${def.label} workspace` })).toBeTruthy();
    // The shell also asks for the sandbox status, so the probe is one of the calls, not the first.
    expect(calledUrls(fetchImpl).some((url) => url.includes(probePath(def.persona)))).toBe(true);
  });

  it("nav shows only entries suggested by roles", async () => {
    setup("/workspaces/viewer", 200, ["Viewer", "Auditor"]);
    await screen.findByTestId("workspace-pages");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const links = Array.from(nav.querySelectorAll("a")).map((a) => a.textContent);
    expect(links).toEqual(["Viewer", "Auditor"]);
  });

  it("no roles yields no workspace nav entries", () => {
    expect(workspaceNavItems([])).toEqual([]);
  });

  it("URL to a hidden workspace still calls the API and renders forbidden on 403", async () => {
    const fetchImpl = setup("/workspaces/admin", 403, ["Viewer"]);
    await screen.findByTestId("forbidden-state");
    expect(fetchImpl).toHaveBeenCalled();
    expect(calledUrls(fetchImpl).some((url) => url.includes("/api/v1/workspaces/admin"))).toBe(
      true,
    );
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(nav.textContent).not.toContain("Admin");
    expect(screen.queryByTestId("workspace-pages")).toBeNull();
  });

  it("admin landing says the summaries could not be read, never zero", async () => {
    setup("/workspaces/admin", 200, NS_ROLES);
    await screen.findByTestId("admin-areas");
    await waitFor(() =>
      expect(screen.getByTestId("checklist-summary").textContent).toContain("could not be read"),
    );
    expect(screen.getByTestId("restart-summary").textContent).toContain("could not be read");
  });

  it("shows a loading state while the probe is in flight", () => {
    const fetchImpl = vi.fn<typeof fetch>(() => new Promise<Response>(() => undefined));
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("t"),
      fetchImpl,
      maxRetries: 0,
    });
    const router = createMemoryRouter(
      createAppRoutes({ extraRoutes: workspaceRoutes, navItems: workspaceNavItems(NS_ROLES) }),
      { initialEntries: ["/workspaces/viewer"] },
    );
    render(
      <QueryProvider client={client}>
        <RouterProvider router={router} />
      </QueryProvider>,
    );
    expect(screen.getByLabelText("Loading the Viewer workspace")).toBeTruthy();
    expect(screen.queryByTestId("workspace-pages")).toBeNull();
  });

  it("renders the persona page as cards with a status indicator", async () => {
    setup("/workspaces/steward", 200, NS_ROLES);
    await screen.findByTestId("workspace-pages");
    expect(document.querySelectorAll('[data-slot="panel"]').length).toBe(2);
    expect(document.querySelector('[data-slot="health-indicator"]')?.textContent).toBe(
      "Service answered",
    );
  });

  it("503 shows an error state, not empty data", async () => {
    setup("/workspaces/steward", 503, NS_ROLES);
    await waitFor(() => expect(screen.getByTestId("error-state")).toBeTruthy());
    expect(screen.queryByTestId("forbidden-state")).toBeNull();
    expect(screen.queryByTestId("workspace-pages")).toBeNull();
  });
});
