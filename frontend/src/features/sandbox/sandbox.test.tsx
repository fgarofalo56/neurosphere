import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import {
  SANDBOX_STORAGE_KEY,
  SandboxBanner,
  SandboxToggle,
  sandboxRoutes,
  sandboxStatusPath,
  useSandboxStore,
  STRINGS,
} from "./index";

// Display-only role: an Admin sees the Connectors link, anyone else is told to ask one.
const roleState = vi.hoisted(() => ({ roles: ["Admin"] as string[] }));

vi.mock("../../auth/useRoles", () => ({
  useRoles: () => ({ roles: roleState.roles, label: "", hasRoles: roleState.roles.length > 0 }),
}));

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

beforeEach(() => {
  roleState.roles = ["Admin"];
  window.localStorage.clear();
  useSandboxStore.setState({ enabled: false });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("SandboxBanner", () => {
  it("is absent when sandbox mode is off", () => {
    render(<SandboxBanner />);
    expect(screen.queryByRole("region")).toBeNull();
    expect(screen.queryByTestId("sandbox-banner")).toBeNull();
  });

  it("is a named region when sandbox mode is on", () => {
    useSandboxStore.setState({ enabled: true });
    render(<SandboxBanner />);
    const region = screen.getByRole("region", { name: STRINGS.bannerName });
    expect(region.getAttribute("aria-label")).toBe("Sandbox mode: synthetic data only");
    expect(region.textContent).toContain("synthetic dataset");
  });
});

const WITH_SANDBOX = {
  environment: "sandbox",
  synthetic: true,
  customer_id: "synthco",
  available: true,
  unavailable_reason: null,
  database: "sandbox-neurosphere",
  counts: {},
  relations: 0,
  total: 0,
};

/** What a deployment without a sandbox answers (issue 560): 200, not an error. */
const WITHOUT_SANDBOX = {
  ...WITH_SANDBOX,
  available: false,
  unavailable_reason: "sandbox_not_in_deployment",
  database: null,
};

function renderToggle(reply: { status: number; body: unknown }): void {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl: () =>
      Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status })),
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <SandboxToggle />
      <SandboxBanner />
    </QueryProvider>,
  );
}

describe("SandboxToggle", () => {
  it("is absent, and turns a stale sandbox mode off, when the deployment has no sandbox", async () => {
    useSandboxStore.setState({ enabled: true });
    renderToggle({ status: 200, body: WITHOUT_SANDBOX });
    await waitFor(() => expect(screen.queryByRole("switch")).toBeNull());
    await waitFor(() => expect(useSandboxStore.getState().enabled).toBe(false));
    expect(screen.queryByTestId("sandbox-banner")).toBeNull();
  });

  it.each([
    ["the status call is forbidden", { status: 403, body: { status: 403, code: "forbidden" } }],
    ["the status call fails", { status: 500, body: { status: 500, code: "internal" } }],
  ])("stays when %s: only an explicit answer hides it", async (_name, reply) => {
    useSandboxStore.setState({ enabled: true });
    renderToggle(reply);
    // Let the failed answer settle before asserting nothing changed.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByRole("switch", { name: STRINGS.toggleLabel })).toBeTruthy();
    expect(useSandboxStore.getState().enabled).toBe(true);
  });

  it("flips the store, shows the banner and persists the choice", async () => {
    const user = userEvent.setup();
    renderToggle({ status: 200, body: WITH_SANDBOX });
    const toggle = screen.getByRole("switch", { name: STRINGS.toggleLabel });
    expect(toggle).toHaveProperty("checked", false);

    await user.click(toggle);
    expect(useSandboxStore.getState().enabled).toBe(true);
    expect(screen.getByRole("region", { name: STRINGS.bannerName })).toBeTruthy();
    const stored = JSON.parse(window.localStorage.getItem(SANDBOX_STORAGE_KEY) ?? "{}") as {
      state?: { enabled?: boolean };
    };
    expect(stored.state?.enabled).toBe(true);

    await user.click(toggle);
    expect(useSandboxStore.getState().enabled).toBe(false);
    expect(screen.queryByRole("region")).toBeNull();
    const cleared = JSON.parse(window.localStorage.getItem(SANDBOX_STORAGE_KEY) ?? "{}") as {
      state?: { enabled?: boolean };
    };
    expect(cleared.state?.enabled).toBe(false);
  });
});

describe("sandbox page", () => {
  function setup(reply: { status: number; body: unknown }) {
    const paths: string[] = [];
    const fetchImpl = vi.fn<typeof fetch>((input) => {
      const url = new URL(String(input));
      paths.push(url.pathname);
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    });
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("t"),
      fetchImpl,
      maxRetries: 0,
    });
    const router = createMemoryRouter(sandboxRoutes, { initialEntries: ["/sandbox"] });
    render(
      <QueryProvider client={client}>
        <RouterProvider router={router} />
      </QueryProvider>,
    );
    return { paths };
  }

  it("renders the status summary from the API", async () => {
    const { paths } = setup({
      status: 200,
      body: {
        environment: "sandbox",
        synthetic: true,
        customer_id: "synthco",
        database: "sandbox-neurosphere",
        counts: { domain: 4, agent: 12 },
        relations: 30,
        total: 46,
      },
    });
    await waitFor(() => expect(screen.getByTestId("sandbox-total").textContent).toBe("46"));
    expect(paths).toEqual([sandboxStatusPath()]);
    expect(screen.getByTestId("sandbox-flags").textContent).toContain("sandbox");
    const rows = screen.getAllByTestId("sandbox-row").map((r) => r.textContent);
    expect(rows).toEqual([`${STRINGS.kinds.domain}4`, `${STRINGS.kinds.agent}12`]);
    expect(screen.getByRole("heading", { level: 1, name: STRINGS.pageTitle })).toBeTruthy();
  });

  it("shows an explicit empty state when the sandbox holds no documents", async () => {
    setup({
      status: 200,
      body: {
        environment: "sandbox",
        synthetic: true,
        customer_id: "synthco",
        database: "sandbox-neurosphere",
        counts: {},
        relations: 0,
        total: 0,
      },
    });
    await screen.findByTestId("sandbox-total");
    expect(screen.getByText("The sandbox holds no documents")).toBeTruthy();
    const next = screen.getByRole("link", { name: "Connect a real source instead" });
    expect(next.getAttribute("href")).toBe("/admin/sources/connectors");
    expect(screen.queryAllByTestId("sandbox-row")).toHaveLength(0);
  });

  it("tells someone who is not an administrator to ask one, with no Connectors link", async () => {
    roleState.roles = ["Viewer"];
    setup({
      status: 200,
      body: {
        environment: "sandbox",
        synthetic: true,
        customer_id: "synthco",
        database: "sandbox-neurosphere",
        counts: {},
        relations: 0,
        total: 0,
      },
    });
    await screen.findByTestId("sandbox-total");
    expect(screen.getByText("Ask an administrator to connect a source")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Connect a real source instead" })).toBeNull();
  });

  it("shows a loading state until the status arrives", () => {
    const fetchImpl = vi.fn<typeof fetch>(() => new Promise<Response>(() => undefined));
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("t"),
      fetchImpl,
      maxRetries: 0,
    });
    const router = createMemoryRouter(sandboxRoutes, { initialEntries: ["/sandbox"] });
    render(
      <QueryProvider client={client}>
        <RouterProvider router={router} />
      </QueryProvider>,
    );
    expect(screen.getByLabelText(STRINGS.loading)).toBeTruthy();
    expect(screen.queryByTestId("sandbox-total")).toBeNull();
  });

  it("says a local stack has not been seeded, and how to seed it", async () => {
    setup({
      status: 200,
      body: { ...WITHOUT_SANDBOX, unavailable_reason: "sandbox_not_seeded" },
    });
    const box = await screen.findByTestId("sandbox-not-available");
    expect(box.textContent).toContain(STRINGS.notSeeded);
    expect(box.textContent).toContain("make seed");
    expect(box.textContent).not.toContain(STRINGS.notInDeployment);
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it("says the sandbox is not in this deployment, with no switch and no retry", async () => {
    setup({ status: 200, body: WITHOUT_SANDBOX });
    const box = await screen.findByTestId("sandbox-not-available");
    expect(box.textContent).toContain(STRINGS.notInDeployment);
    expect(screen.getByRole("heading", { level: 1, name: STRINGS.pageTitle })).toBeTruthy();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("button", { name: STRINGS.retry })).toBeNull();
    expect(screen.queryByTestId("sandbox-error")).toBeNull();
    expect(screen.queryByTestId("sandbox-total")).toBeNull();
  });

  it("shows an access-denied state on 403, not an empty summary", async () => {
    setup({ status: 403, body: { status: 403, code: "forbidden" } });
    const alert = await screen.findByTestId("sandbox-error");
    expect(alert.textContent).toContain(STRINGS.forbidden);
    expect(screen.queryByTestId("sandbox-total")).toBeNull();
  });
});
