import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../../api/index.js";
import { BriefingHome } from "./BriefingHome";

const domainState = vi.hoisted(() => ({
  value: { domainId: "", status: "ready" as string },
}));

// Display-only role: an Admin sees the Connectors links, anyone else is told to ask one.
const roleState = vi.hoisted(() => ({ roles: ["Admin"] as string[] }));

vi.mock("../../../../auth/useRoles", () => ({
  useRoles: () => ({ roles: roleState.roles, label: "", hasRoles: roleState.roles.length > 0 }),
}));

vi.mock("../../../../app/domain", () => ({
  NO_DOMAINS_MESSAGE: "No domains are assigned to you",
  useSelectedDomain: () => domainState.value,
}));

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

// Charts, KPI cards and five reads per render: a loaded machine exceeds the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(() => {
  cleanup();
  domainState.value = { domainId: "", status: "ready" };
  roleState.roles = ["Admin"];
});

const DOMAIN = ["commercial", "t", "sandbox", "domain", "finance"].join(":");

function sourcesBody(states: readonly [string, string, string, string]) {
  const keys = ["foundry", "billing", "apim_gateway", "azure_monitor_telemetry"];
  return {
    sources: keys.map((source, i) => ({
      source,
      state: states[i],
      last_success_at: null,
      available: true,
    })),
  };
}

const value = (v: number | null, complete = true) => ({
  value: v,
  status: v === null ? "unknown" : "known",
  complete,
  price_version: null,
});

const COST_BODY = {
  series: [
    {
      key: "estimated:USD",
      label: "Estimated",
      kind: "estimated",
      unit: "currency",
      currency: "USD",
      total: value(12.5),
      points: [
        { t: "2026-12-10T00:00:00Z", value: value(5) },
        { t: "2026-12-11T00:00:00Z", value: value(null, false) },
        { t: "2026-12-12T00:00:00Z", value: value(7.5) },
      ],
    },
  ],
};

type Handler = () => Response;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status === 200 ? "application/json" : "application/problem+json" },
  });
}

interface Routes {
  sources: Handler;
  cost: Handler;
  review: Handler;
  approval: Handler;
  confirmation: Handler;
}

const ALL_CONNECTED = sourcesBody(["connected", "connected", "connected", "connected"]);

function defaultRoutes(): Routes {
  return {
    sources: () => json(ALL_CONNECTED),
    cost: () => json(COST_BODY),
    review: () => json({ items: [{ id: "r1" }, { id: "r2" }] }),
    approval: () => json({ items: [{}] }),
    confirmation: () => json({ items: [] }),
  };
}

function renderHome(routes: Routes, domainId = DOMAIN) {
  domainState.value = { domainId, status: "ready" };
  const urls: URL[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    urls.push(url);
    const path = url.pathname;
    if (path === "/api/v1/sources/status") return Promise.resolve(routes.sources());
    if (path.endsWith("/cost")) return Promise.resolve(routes.cost());
    if (path.includes("/review/")) return Promise.resolve(routes.review());
    if (path.includes("/actions/") && url.searchParams.get("state") === "awaiting_approval") {
      return Promise.resolve(routes.approval());
    }
    if (path.includes("/actions/")) return Promise.resolve(routes.confirmation());
    return Promise.reject(new Error(`unexpected request ${path}`));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const view = render(
    <QueryProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <BriefingHome />
      </MemoryRouter>
    </QueryProvider>,
  );
  return { ...view, urls };
}

describe("Briefing home: first run", () => {
  it("shows numbered steps, progress and ONE primary button when no source is connected", async () => {
    const routes = defaultRoutes();
    routes.sources = () =>
      json(sourcesBody(["not_connected", "not_connected", "not_connected", "not_connected"]));
    const { urls } = renderHome(routes);
    const first = await screen.findByTestId("briefing-first-run");
    expect(
      within(first).getByRole("heading", {
        level: 1,
        name: "Connect one source and your estate appears.",
      }),
    ).toBeTruthy();
    expect(within(first).getByTestId("first-run-progress").textContent).toBe(
      "0 of 4 sources connected",
    );
    const steps = within(first).getAllByRole("listitem");
    expect(steps).toHaveLength(3);
    expect(within(steps[0] as HTMLElement).getByText("Connect Azure AI Foundry")).toBeTruthy();
    expect(within(steps[1] as HTMLElement).getByText("Up next")).toBeTruthy();
    expect(within(steps[2] as HTMLElement).getByText("Later")).toBeTruthy();
    // One primary action, and it is a link to Connectors.
    const primary = within(first).getByRole("link", { name: "Connect Foundry" });
    expect(primary.getAttribute("href")).toBe("/admin/sources/connectors");
    expect(within(first).queryAllByRole("button")).toHaveLength(0);
    // No chart, no decisions and no domain read while nothing is connected.
    expect(urls.map((u) => u.pathname)).toEqual(["/api/v1/sources/status"]);
  });

  it("moves the primary button to the next step when one source is connected", async () => {
    const routes = defaultRoutes();
    routes.sources = () =>
      json(sourcesBody(["connected", "not_connected", "not_connected", "not_connected"]));
    renderHome(routes);
    const first = await screen.findByTestId("briefing-first-run");
    expect(within(first).getByTestId("first-run-progress").textContent).toBe(
      "1 of 4 sources connected",
    );
    const steps = within(first).getAllByRole("listitem");
    expect(within(steps[0] as HTMLElement).getByText("Connected")).toBeTruthy();
    expect(
      within(steps[1] as HTMLElement).getByRole("link", { name: "Add cost and billing" }),
    ).toBeTruthy();
    expect(within(first).queryByRole("link", { name: "Connect Foundry" })).toBeNull();
    expect(
      within(first).getAllByRole("link", { name: /Add cost and billing|Connect Foundry/ }),
    ).toHaveLength(1);
  });
});

describe("Briefing home: first run for someone who is not an administrator", () => {
  it("asks them to ask an administrator and links nowhere they cannot open", async () => {
    roleState.roles = ["Viewer"];
    const routes = defaultRoutes();
    routes.sources = () =>
      json(sourcesBody(["not_connected", "not_connected", "not_connected", "not_connected"]));
    renderHome(routes);
    const first = await screen.findByTestId("briefing-first-run");
    expect(within(first).getByTestId("first-run-ask-admin").textContent).toBe(
      "Ask an administrator to connect a source",
    );
    expect(within(first).queryByRole("link", { name: "Connect Foundry" })).toBeNull();
    const hrefs = within(first)
      .queryAllByRole("link")
      .map((a) => a.getAttribute("href"));
    expect(hrefs.some((h) => h?.startsWith("/admin"))).toBe(false);
  });

  it("does not link the spend empty state to Connectors", async () => {
    roleState.roles = ["Viewer"];
    const routes = defaultRoutes();
    routes.cost = () => json({ series: [] });
    renderHome(routes, DOMAIN);
    await screen.findByText("Ask an administrator to connect a source");
    expect(
      screen.queryAllByRole("link").some((a) => a.getAttribute("href")?.startsWith("/admin")),
    ).toBe(false);
  });
});

describe("Briefing home: running estate", () => {
  it("opens with one sentence, the four figures in words, decisions with one link each, then spending", async () => {
    const routes = defaultRoutes();
    routes.sources = () => json(sourcesBody(["connected", "failing", "connected", "connected"]));
    renderHome(routes);
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Three things need a decision this week, and three of four sources are reporting.",
    });
    expect(heading).toBeTruthy();

    const figures = within(screen.getByTestId("briefing-figures"));
    await figures.findByText("$12.50");
    expect(figures.getByText("spent in the last 7 days")).toBeTruthy();
    expect(figures.getByText("items waiting for review")).toBeTruthy();
    expect(figures.getByText("2")).toBeTruthy();
    expect(figures.getByText("action waiting for approval")).toBeTruthy();
    expect(figures.getByText("None are waiting for your confirmation")).toBeTruthy();
    expect(figures.getByText("3 of 4")).toBeTruthy();
    expect(figures.getByText("One has stopped reporting")).toBeTruthy();

    const decisions = within(screen.getByRole("region", { name: "Needs a decision" }));
    const items = decisions.getAllByRole("listitem");
    expect(items).toHaveLength(3);
    for (const item of items) {
      // Exactly one button, and it is a link.
      expect(within(item).getAllByRole("link")).toHaveLength(1);
      expect(within(item).queryAllByRole("button")).toHaveLength(0);
    }
    expect(within(items[0] as HTMLElement).getByText("2 items wait for review")).toBeTruthy();
    expect(
      within(items[2] as HTMLElement)
        .getByRole("link", { name: "Open Connectors" })
        .getAttribute("href"),
    ).toBe("/admin/sources/connectors");
    expect(screen.queryByTestId("decisions-unavailable")).toBeNull();

    const spending = within(screen.getByRole("region", { name: "Spending" }));
    expect((await spending.findByTestId("spend-sentence")).textContent).toBe(
      "You spent $12.50 (estimated) on AI in the last 7 days.",
    );
    expect(spending.getByRole("link", { name: "Open cost report" }).getAttribute("href")).toBe(
      `/dashboards/cost?domain_id=${encodeURIComponent(DOMAIN)}`,
    );
  });

  it("never prints 'unknown' or a canonical id", async () => {
    const routes = defaultRoutes();
    routes.cost = () => json({ series: [] });
    const { container } = renderHome(routes);
    await screen.findByTestId("briefing-home");
    await screen.findByText("No spend recorded yet.");
    expect(container.textContent?.toLowerCase()).not.toContain("unknown");
    expect(container.textContent).not.toContain(DOMAIN);
    expect(within(screen.getByTestId("briefing-figures")).getByText("No data yet")).toBeTruthy();
  });

  it("says how many reads could not be loaded and never shows them as zero", async () => {
    const routes = defaultRoutes();
    routes.review = () => json({ status: 500, code: "internal" }, 500);
    renderHome(routes);
    const note = await screen.findByTestId("decisions-unavailable");
    expect(note.textContent).toBe(
      "One of four checks could not be loaded, so this list may be incomplete.",
    );
    const figures = within(screen.getByTestId("briefing-figures"));
    await waitFor(() => expect(figures.getByText("Could not load")).toBeTruthy());
    expect(figures.getByRole("button", { name: "Retry" })).toBeTruthy();
    expect(figures.queryByText("0")).toBeNull();
  });

  it("with nothing to decide, says so and names the next step", async () => {
    const routes = defaultRoutes();
    routes.review = () => json({ items: [] });
    routes.approval = () => json({ items: [] });
    routes.confirmation = () => json({ items: [] });
    renderHome(routes);
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Nothing needs a decision this week, and all four sources are reporting.",
      }),
    ).toBeTruthy();
    const decisions = within(screen.getByRole("region", { name: "Needs a decision" }));
    expect(decisions.getByText("Nothing needs a decision right now.")).toBeTruthy();
    expect(decisions.getByRole("link", { name: "See the estate map" }).getAttribute("href")).toBe(
      `/map?domain_id=${encodeURIComponent(DOMAIN)}`,
    );
  });

  it("falls back to the running home when the source status cannot be read", async () => {
    const routes = defaultRoutes();
    routes.sources = () => json({ status: 403, code: "forbidden" }, 403);
    renderHome(routes);
    expect(await screen.findByTestId("briefing-home")).toBeTruthy();
    expect(screen.queryByTestId("briefing-first-run")).toBeNull();
  });
});

describe("Briefing home: no domain", () => {
  it("names the next step when the account has no domain", async () => {
    renderHome(defaultRoutes(), "");
    expect(await screen.findByText("No domains are assigned to you")).toBeTruthy();
    // Nobody can connect a source for an account with no domain: the next step is a sentence.
    expect(screen.getByText("Ask an administrator to give you access to a domain.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Connect a source" })).toBeNull();
  });
});

const madeUp = {
  value: 4,
  status: "known",
  complete: true,
  price_version: null,
  synthetic_prices: true,
};
const noPrice = { value: null, status: "unknown", complete: false, price_version: null };
const PRICE_SERIES = [
  {
    key: "estimated:USD",
    label: "Estimated cost (USD)",
    kind: "estimated",
    unit: "currency",
    currency: "USD",
    total: madeUp,
    points: [{ t: "2026-12-10T00:00:00Z", value: madeUp }],
  },
  {
    key: "estimated:XXX",
    label: "Estimated cost (currency undetermined)",
    kind: "estimated",
    unit: "currency",
    currency: null,
    total: noPrice,
    points: [{ t: "2026-12-10T00:00:00Z", value: noPrice }],
  },
];

describe("Briefing home: prices", () => {
  it("carries the synthetic note into the sentence and says some calls have no price", async () => {
    renderHome({ ...defaultRoutes(), cost: () => json({ series: PRICE_SERIES }) });
    const sentence = await screen.findByTestId("spend-sentence");
    expect(sentence.textContent).toBe(
      "You spent $4.00 (estimated, synthetic price list, not real prices) on AI in the last 7 days.",
    );
    expect(screen.getByRole("note", { name: "Some calls have no price" })).toBeTruthy();
    expect(
      screen.getByRole("group", { name: /, synthetic price list, not real prices$/ }),
    ).toBeTruthy();
  });

  it("does not claim no spend when every call is unpriced", async () => {
    renderHome({ ...defaultRoutes(), cost: () => json({ series: PRICE_SERIES.slice(1) }) });
    expect(await screen.findAllByRole("note", { name: "Some calls have no price" })).toHaveLength(
      2,
    );
    expect(screen.queryByText("No spend recorded yet.")).toBeNull();
  });
});
