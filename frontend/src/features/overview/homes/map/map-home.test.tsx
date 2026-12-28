import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../../api/index.js";
import { AppThemeProvider } from "../../../../design-system";
import { problemResponse, stubResizeObserver } from "../../../../app/test-support";
import { useSandboxStore } from "../../../sandbox/store";
import type { SourceStatusEntry } from "../../../source-status/types";
import { MapHome } from "./MapHome";

vi.setConfig({ testTimeout: 20_000 });
// Sigma crashes jsdom: the renderer is mocked by path (as route-manifest.test.ts does) and the
// estate canvas is replaced by a stand-in that drives the same props, handle and URL parameter.
vi.mock("../../../map/renderer", () => ({ createMapRenderer: vi.fn() }));

const spies = vi.hoisted(() => ({
  expand: vi.fn<(id: string) => void>(),
  domain: { domainId: "d:1", status: "ready" as "ready" | "loading" | "forbidden" | "error" },
  roles: { roles: ["Admin"] as string[] },
}));

vi.mock("../../../../app/domain", () => ({
  NO_DOMAINS_MESSAGE: "No domains are assigned to you",
  useSelectedDomain: () => spies.domain,
}));
vi.mock("../../../../auth/useRoles", () => ({
  useRoles: () => ({
    roles: spies.roles.roles,
    label: spies.roles.roles.join(", "),
    hasRoles: spies.roles.roles.length > 0,
  }),
}));

vi.mock("../../../map/estate", async () => {
  const { useImperativeHandle } = await import("react");
  const { useSearchParams } = await import("react-router");
  const { Button } = await import("@fluentui/react-components");
  interface Props {
    readonly domainId: string;
    readonly onSelect?: (selection: unknown) => void;
    readonly ref?: React.Ref<unknown>;
  }
  function EstateMap({ domainId, onSelect, ref }: Props) {
    const [, setParams] = useSearchParams();
    const setNode = (id: string | null): void =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id === null) next.delete("node");
          else next.set("node", id);
          return next;
        },
        { replace: true },
      );
    useImperativeHandle(ref, () => ({
      select: setNode,
      expandCluster: spies.expand,
      centreOn: () => undefined,
    }));
    return (
      <div data-testid="estate-map" data-domain={domainId}>
        <Button
          onClick={() => {
            setNode("n:refund");
            onSelect?.({
              id: "n:refund",
              label: "Refund agent",
              kind: "agent",
              health: "ok",
              clusterId: null,
              memberCount: null,
              expandable: false,
            });
          }}
        >
          Draw refund agent
        </Button>
        <Button
          onClick={() => {
            setNode("c:support");
            onSelect?.({
              id: "c:support",
              label: "Support",
              kind: "cluster",
              health: "ok",
              clusterId: null,
              memberCount: 120,
              expandable: true,
            });
          }}
        >
          Draw support cluster
        </Button>
      </div>
    );
  }
  return { EstateMap };
});

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  spies.domain.domainId = "d:1";
  spies.domain.status = "ready";
  spies.roles.roles = ["Admin"];
  spies.expand.mockClear();
  useSandboxStore.setState({ enabled: false });
});
afterEach(() => {
  cleanup();
  useSandboxStore.setState({ enabled: false });
});

function src(key: SourceStatusEntry["source"], state: SourceStatusEntry["state"]) {
  return { source: key, state, last_success_at: null, available: true };
}
const CONNECTED = [
  src("foundry", "connected"),
  src("billing", "connected"),
  src("apim_gateway", "failing"),
  src("azure_monitor_telemetry", "not_connected"),
];
const NONE_CONNECTED = [
  src("foundry", "not_connected"),
  src("billing", "not_connected"),
  src("apim_gateway", "not_connected"),
  src("azure_monitor_telemetry", "not_connected"),
];
const ONE_CONNECTED = [
  src("foundry", "connected"),
  src("billing", "not_connected"),
  src("apim_gateway", "not_connected"),
  src("azure_monitor_telemetry", "not_connected"),
];

const NODE_METRICS = {
  tokens: 1200,
  context_size: null,
  frequency: 4.5,
  latency_p95_ms: 320,
  health: "degraded",
};
function vnode(id: string, label: string, kind = "agent") {
  return {
    id,
    kind,
    label,
    cluster_id: null,
    member_count: null,
    metrics: NODE_METRICS,
    facets: { environment: "production", cloud: "commercial", tags: ["finance"], error_count: 3 },
  };
}
const NEIGHBOURHOOD = {
  domain_id: "d:1",
  nodes: [vnode("n:refund", "Refund agent"), vnode("m:gpt", "gpt-4o", "model")],
  edges: [],
  truncated: false,
  truncation_reason: null,
  next_cursor: null,
  coverage: { state: "complete", lag_seconds: 0, as_of: null },
};
const COST = {
  series: [
    {
      key: "est",
      label: "Estimated",
      kind: "estimated",
      unit: "currency",
      currency: "USD",
      total: { value: 1250, status: "known", complete: true, price_version: null },
      points: [
        {
          t: "2026-12-14",
          value: { value: 100, status: "known", complete: true, price_version: null },
        },
        {
          t: "2026-12-15",
          value: { value: 180, status: "known", complete: true, price_version: null },
        },
      ],
    },
  ],
};

type Reply = () => Response;
const ok =
  (body: unknown): Reply =>
  () =>
    new Response(JSON.stringify(body), { status: 200 });

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

function renderHome(replies: Readonly<Record<string, Reply>>, path = "/") {
  const calls: URL[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    calls.push(url);
    const key = Object.keys(replies).find((k) => url.pathname.includes(k));
    const reply = key === undefined ? undefined : replies[key];
    return Promise.resolve(reply === undefined ? problemResponse(404) : reply());
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <AppThemeProvider>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <MapHome />
          <Where />
        </MemoryRouter>
      </QueryProvider>
    </AppThemeProvider>,
  );
  return calls;
}

const RUNNING: Record<string, Reply> = {
  "/sources/status": ok({ sources: CONNECTED }),
  "/dashboards/domains/": ok(COST),
  "/review/domains/": ok({ items: [{ id: "r1" }, { id: "r2" }, { id: "r3" }] }),
  "/actions/domains/": ok({ items: [] }),
  "/neighborhood/": ok(NEIGHBOURHOOD),
};

describe("Map home: first run", () => {
  it("shows numbered steps and 0 of 4 instead of an empty canvas, with one action", async () => {
    renderHome({ "/sources/status": ok({ sources: NONE_CONNECTED }) });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Your map is empty" }),
    ).toBeTruthy();
    expect(screen.getByTestId("first-run-progress").textContent).toBe("0 of 4 sources connected");
    const steps = within(
      screen.getByRole("list", { name: "Steps to a populated map" }),
    ).getAllByRole("listitem");
    expect(steps).toHaveLength(4);
    expect(steps[0]?.textContent).toContain("Connect Foundry");
    const connect = screen.getByRole("link", { name: "Connect Azure AI Foundry" });
    expect(connect.getAttribute("href")).toBe("/admin/sources/connectors");
    expect(screen.queryByTestId("estate-map")).toBeNull();
  });

  it("still applies with one source connected, and marks that step done", async () => {
    renderHome({ "/sources/status": ok({ sources: ONE_CONNECTED }) });
    expect(await screen.findByText("1 of 4 sources connected")).toBeTruthy();
    const first = screen.getAllByRole("listitem")[0];
    expect(first?.getAttribute("data-done")).toBe("true");
  });

  it("tells a person who cannot connect sources to ask an administrator", async () => {
    spies.roles.roles = ["Viewer"];
    renderHome({ "/sources/status": ok({ sources: NONE_CONNECTED }) });
    await screen.findByText("0 of 4 sources connected");
    expect(screen.queryByRole("link", { name: "Connect Azure AI Foundry" })).toBeNull();
    expect(screen.getByText("Ask an administrator to connect a source")).toBeTruthy();
  });

  it("is not shown in the sandbox, which has synthetic data", async () => {
    useSandboxStore.setState({ enabled: true });
    renderHome({ "/sources/status": ok({ sources: NONE_CONNECTED }) });
    expect(await screen.findByTestId("estate-map")).toBeTruthy();
    expect(screen.queryByText("Your map is empty")).toBeNull();
  });
});

describe("Map home: the running estate", () => {
  it("shows the heading, KPI strip, canvas, sources, spend and a Table view link", async () => {
    renderHome(RUNNING);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Estate at a glance" }),
    ).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByTestId("map-table-link").getAttribute("href")).toBe(
      "/map/table?domain_id=d%3A1",
    );
    expect(await screen.findByTestId("estate-map")).toBeTruthy();
    const strip = screen.getByTestId("kpi-strip");
    await waitFor(() => expect(within(strip).getByText("$1,250.00")).toBeTruthy());
    expect(within(strip).getByText("3")).toBeTruthy();
    expect(within(strip).getByText("Spend, 7 days (estimated)")).toBeTruthy();
    expect(within(await screen.findByTestId("sources-card")).getAllByRole("listitem")).toHaveLength(
      4,
    );
    const spend = screen.getByTestId("spend-card");
    await waitFor(() => expect(within(spend).getByText("$180.00")).toBeTruthy());
    expect(screen.queryByText("unknown")).toBeNull();
    expect(screen.queryByTestId("estate-inspector")).toBeNull();
  });

  it("shows a KPI that could not load as 'Could not load' with Retry, never 0", async () => {
    renderHome({ ...RUNNING, "/review/domains/": () => problemResponse(500) });
    const strip = await screen.findByTestId("kpi-strip");
    await waitFor(() => expect(within(strip).getByText("Could not load")).toBeTruthy());
    expect(within(strip).getByRole("button", { name: "Retry" })).toBeTruthy();
    // The two empty action queues are real zeros; the failed review read is not one.
    expect(within(strip).getAllByText("0")).toHaveLength(2);
    const review = within(strip).getByRole("group", { name: "Waiting for review" });
    expect(within(review).queryByText("0")).toBeNull();
  });

  it("shows no data with the next step when there is no cost series", async () => {
    renderHome({ ...RUNNING, "/dashboards/domains/": ok({ series: [] }) });
    const strip = await screen.findByTestId("kpi-strip");
    await waitFor(() => expect(within(strip).getByText("No data yet")).toBeTruthy());
    expect(
      within(strip).getByRole("link", { name: "Connect cost and billing" }).getAttribute("href"),
    ).toBe("/admin/sources/connectors");
  });

  it("filters the map by layer through the URL, shared with the table", async () => {
    renderHome(RUNNING);
    const user = userEvent.setup();
    const group = await screen.findByRole("radiogroup", { name: "Map layers" });
    expect(
      (within(group).getByRole("radio", { name: "Everything" }) as HTMLInputElement).checked,
    ).toBe(true);
    await user.click(within(group).getByRole("radio", { name: "Agents" }));
    await waitFor(() =>
      expect(screen.getByTestId("where").textContent).toContain("node_type=agent"),
    );
    await user.click(within(group).getByRole("radio", { name: "Everything" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).not.toContain("node_type"));
  });

  it("makes the map reads once the domain is known and adds no unknown route", async () => {
    const calls = renderHome(RUNNING);
    await screen.findByTestId("estate-map");
    await waitFor(() => expect(calls.length).toBeGreaterThan(3));
    for (const url of calls) {
      expect(url.pathname).toMatch(
        /\/api\/v1\/(sources\/status|dashboards\/domains\/|review\/domains\/|actions\/domains\/|map\/domains\/)/,
      );
    }
  });
});

describe("Map home: the inspector", () => {
  it("opens when a node is selected, with names first, metrics and Open full page links", async () => {
    renderHome(RUNNING);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draw refund agent" }));
    const inspector = await screen.findByTestId("estate-inspector");
    expect(within(inspector).getByText("Refund agent")).toBeTruthy();
    expect(inspector.querySelector('[data-slot="entity-id"]')?.textContent).toContain("n:refund");
    const facts = await within(inspector).findByTestId("inspector-facts");
    expect(within(facts).getByText("1200")).toBeTruthy();
    expect(within(facts).getByText("production")).toBeTruthy();
    expect(within(facts).getByText("3 failed requests")).toBeTruthy();
    // Unknown metrics are said in words, never shown as 0.
    expect(within(facts).getByText("No data yet")).toBeTruthy();
    expect(within(inspector).getByRole("heading", { name: "Open full page" })).toBeTruthy();
    expect(
      within(inspector).getByRole("link", { name: "Cost dashboard" }).getAttribute("href"),
    ).toBe("/dashboards/cost?domain_id=d%3A1");
    expect(
      within(inspector).getByRole("link", { name: "Open the table view" }).getAttribute("href"),
    ).toBe("/map/table?domain_id=d%3A1");
  });

  it("moves to a neighbour from the keyboard-reachable list and closes with its button", async () => {
    renderHome(RUNNING);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draw refund agent" }));
    const inspector = await screen.findByTestId("estate-inspector");
    const connected = await within(inspector).findByTestId("inspector-connected");
    await user.click(within(connected).getByRole("button", { name: "gpt-4o" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toContain("node=m%3Agpt"));
    await user.click(
      within(screen.getByTestId("estate-inspector")).getByRole("button", { name: "Close details" }),
    );
    await waitFor(() => expect(screen.queryByTestId("estate-inspector")).toBeNull());
    expect(screen.getByTestId("where").textContent).not.toContain("node=");
  });

  it("shows a cluster's members and an Expand button, and makes no neighbourhood read", async () => {
    const calls = renderHome(RUNNING);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draw support cluster" }));
    const inspector = await screen.findByTestId("estate-inspector");
    expect(within(inspector).getByTestId("inspector-members").textContent).toBe("120 members");
    await user.click(within(inspector).getByRole("button", { name: "Expand cluster" }));
    expect(spies.expand).toHaveBeenCalledWith("c:support");
    expect(calls.some((u) => u.pathname.includes("/neighborhood/"))).toBe(false);
  });

  it("says so when the details cannot be loaded and offers a retry", async () => {
    renderHome({ ...RUNNING, "/neighborhood/": () => problemResponse(500) });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draw refund agent" }));
    const inspector = await screen.findByTestId("estate-inspector");
    expect(
      await within(inspector).findByText("Could not load the details of this node."),
    ).toBeTruthy();
    expect(within(inspector).getByRole("button", { name: "Try again" })).toBeTruthy();
    // The links stay: the inspector is still a way to the full pages.
    expect(within(inspector).getByRole("link", { name: "Trace replay" })).toBeTruthy();
  });

  it("opens from a search result for a node the canvas has not drawn", async () => {
    renderHome({
      ...RUNNING,
      "/search": ok({
        domain_id: "d:1",
        matches: [{ node: vnode("n:refund", "Refund agent"), cluster_id: "c:support" }],
        counts: { by_kind: {}, by_health: {}, by_environment: {}, by_cloud: {} },
        truncated: false,
        truncation_reason: null,
        coverage: { state: "complete", lag_seconds: 0, as_of: null },
      }),
    });
    const user = userEvent.setup();
    const box = await screen.findByRole("combobox", { name: /search/i });
    await user.type(box, "refund");
    const option = await screen.findByRole("option", { name: /Refund agent/ }, { timeout: 5000 });
    await user.click(option);
    const inspector = await screen.findByTestId("estate-inspector");
    expect(within(inspector).getByText("Refund agent")).toBeTruthy();
    expect(screen.getByTestId("where").textContent).toContain("node=n%3Arefund");
  });
});

describe("Map home: no domain", () => {
  it("shows a loading state while the domains load", () => {
    spies.domain.domainId = "";
    spies.domain.status = "loading";
    renderHome({});
    expect(screen.getByLabelText("Loading your domains...")).toBeTruthy();
  });

  it("names the next step when no domain is assigned, as words not an error", () => {
    spies.domain.domainId = "";
    spies.domain.status = "ready";
    renderHome({});
    expect(screen.getByText("No domains are assigned to you")).toBeTruthy();
    expect(screen.getByText("Ask an administrator to give you access to a domain.")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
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

describe("Map home: prices", () => {
  it("marks synthetic spend and replaces the unpriced card with a sentence", async () => {
    renderHome({ ...RUNNING, "/dashboards/domains/": ok({ series: PRICE_SERIES }) });
    const strip = await screen.findByTestId("kpi-strip");
    expect(
      await within(strip).findByRole("group", {
        name: "Spend, 7 days (estimated), synthetic price list, not real prices",
      }),
    ).toBeTruthy();
    const note = within(strip).getByRole("note", { name: "Some calls have no price" });
    expect(within(note).getByRole("link", { name: "Set prices" })).toBeTruthy();
    expect(within(strip).queryByText("No data yet")).toBeNull();
    expect(within(strip).queryByRole("link", { name: "Connect cost and billing" })).toBeNull();
    const spend = screen.getByTestId("spend-card");
    await waitFor(() =>
      expect(within(spend).getByText("synthetic price list, not real prices")).toBeTruthy(),
    );
    expect(document.body.textContent).not.toContain("XXX");
  });
});
