import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { AppThemeProvider } from "../../../design-system";
import type { SourceStatusEntry } from "../../../features/source-status/types";
import { groupNavItems, type NavItem } from "../../navigation";
import { problemResponse } from "../../test-support";
import type { ShellModel } from "../contract";
import { MAP_TASKS, isTaskCurrent, resolveTasks } from "./tasks";
import { TaskRail } from "./TaskRail";
import { sourcesNeedingAction, waitingCount } from "./useTaskCounts";

vi.setConfig({ testTimeout: 20_000 });
// The rail never imports the renderer; the mock keeps the rule explicit.
vi.mock("../../../features/map/renderer", () => ({ createMapRenderer: vi.fn() }));

afterEach(cleanup);

const ITEMS: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/dashboards/cost", label: "Cost dashboard", group: "Cost & usage" },
  { to: "/recommendations/find", label: "Find an agent", group: "Agents" },
  { to: "/review", label: "Review", group: "Review & curation" },
  { to: "/admin/sources/connectors", label: "Admin: Connectors", group: "Admin" },
  { to: "/map", label: "Map", group: "Agents" },
];

function modelOf(items: readonly NavItem[], selectedTo?: string): ShellModel {
  return {
    items,
    sections: groupNavItems(items),
    selectedTo,
    currentGroup: undefined,
    access: { known: true, roles: [], permissions: new Set<string>() },
    permissions: new Set<string>(),
    domainId: "d:1",
    compact: false,
  };
}

function source(
  key: SourceStatusEntry["source"],
  state: SourceStatusEntry["state"],
  available = true,
): SourceStatusEntry {
  return { source: key, state, last_success_at: null, available };
}

describe("resolveTasks", () => {
  it("lists the five tasks with the page each opens, in task order", () => {
    const resolved = resolveTasks(ITEMS);
    expect(resolved.map((r) => r.task.label)).toEqual([
      "Estate at a glance",
      "Find an agent",
      "Review changes",
      "Investigate cost",
      "Connect sources",
    ]);
    expect(resolved.map((r) => r.item.to)).toEqual([
      "/",
      "/recommendations/find",
      "/review",
      "/dashboards/cost",
      "/admin/sources/connectors",
    ]);
    expect(MAP_TASKS).toHaveLength(5);
  });

  it("hides a task whose page the navigation model does not list", () => {
    const visible = ITEMS.filter((i) => i.to !== "/admin/sources/connectors");
    expect(resolveTasks(visible).map((r) => r.task.key)).not.toContain("sources");
    // The review task falls back to the violations page when the queue is not visible.
    const noReview = ITEMS.filter((i) => i.to !== "/review");
    expect(resolveTasks(noReview).map((r) => r.task.key)).not.toContain("review");
    const withViolations = [...noReview, { to: "/governance/violations", label: "Violations" }];
    expect(resolveTasks(withViolations).find((r) => r.task.key === "review")?.item.to).toBe(
      "/governance/violations",
    );
  });

  it("marks the home current only on /, other tasks on their path and below", () => {
    const home: NavItem = { to: "/", label: "Home" };
    const cost: NavItem = { to: "/dashboards/cost", label: "Cost" };
    expect(isTaskCurrent(home, "/")).toBe(true);
    expect(isTaskCurrent(home, "/map")).toBe(false);
    expect(isTaskCurrent(cost, "/dashboards/cost")).toBe(true);
    expect(isTaskCurrent(cost, "/dashboards/cost/detail")).toBe(true);
    expect(isTaskCurrent(cost, "/dashboards/costly")).toBe(false);
  });
});

describe("task counts (pure)", () => {
  it("sums the lists that loaded, marks a next page with +, and omits an empty or missing total", () => {
    expect(waitingCount([{ items: [1, 2] }, { items: [3] }])?.text).toBe("3");
    expect(waitingCount([{ items: [1], next_cursor: "c" }, undefined])?.text).toBe("1+");
    expect(waitingCount([{ items: [] }, { items: [] }])).toBeNull();
    expect(waitingCount([undefined, undefined])).toBeNull();
    expect(waitingCount([{ items: [1, 2, 3] }])?.words).toBe("3 waiting");
  });

  it("counts failing and unconnected sources that this release can connect", () => {
    expect(sourcesNeedingAction(undefined)).toBeNull();
    expect(sourcesNeedingAction([source("foundry", "connected")])).toBeNull();
    expect(
      sourcesNeedingAction([
        source("foundry", "failing"),
        source("billing", "not_connected"),
        source("apim_gateway", "not_connected", false),
      ])?.text,
    ).toBe("2");
    expect(sourcesNeedingAction([source("foundry", "failing")])?.words).toBe("1 needs attention");
  });
});

type Reply = () => Response;

function renderRail(opts: {
  readonly items?: readonly NavItem[];
  readonly path?: string;
  readonly replies: Readonly<Record<string, Reply>>;
}) {
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    const key = Object.keys(opts.replies).find((k) => url.pathname.includes(k));
    const reply = key === undefined ? undefined : opts.replies[key];
    return Promise.resolve(reply === undefined ? problemResponse(404) : reply());
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const items = opts.items ?? ITEMS;
  render(
    <AppThemeProvider>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[opts.path ?? "/dashboards/cost"]}>
          <TaskRail model={modelOf(items, "/dashboards/cost")} onBrowseAll={() => undefined} />
        </MemoryRouter>
      </QueryProvider>
    </AppThemeProvider>,
  );
  return fetchImpl;
}

const json =
  (body: unknown): Reply =>
  () =>
    new Response(JSON.stringify(body), { status: 200 });

describe("TaskRail", () => {
  it("is the one Primary navigation: five task links carrying the domain, current page marked", () => {
    renderRail({ replies: {} });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const links = within(nav).getAllByRole("link");
    expect(links).toHaveLength(5);
    const cost = within(nav).getByRole("link", { name: /Investigate cost/ });
    expect(cost.getAttribute("href")).toBe("/dashboards/cost?domain_id=d%3A1");
    expect(cost.getAttribute("aria-current")).toBe("page");
    expect(
      within(nav)
        .getByRole("link", { name: /Estate at a glance/ })
        .getAttribute("aria-current"),
    ).toBeNull();
    expect(within(nav).getByRole("button", { name: "Browse all pages" })).toBeTruthy();
  });

  it("shows counts from the existing reads and says them in words", async () => {
    renderRail({
      replies: {
        "/review/domains/": json({ items: [{ id: "a" }, { id: "b" }] }),
        "/actions/domains/": json({ items: [{ intent: { id: "x" } }] }),
        "/sources/status": json({
          sources: [source("foundry", "connected"), source("billing", "failing")],
        }),
      },
    });
    const review = screen.getByRole("link", { name: /Review changes/ });
    // Two lists of the review reads: 2 review items + 1 + 1 actions.
    await waitFor(() => expect(within(review).getByText("4 waiting")).toBeTruthy());
    const sources = screen.getByRole("link", { name: /Connect sources/ });
    await waitFor(() => expect(within(sources).getByText("1 needs attention")).toBeTruthy());
  });

  it("omits a count whose read failed instead of showing 0", async () => {
    const fetchImpl = renderRail({
      replies: {
        "/review/domains/": () => problemResponse(403),
        "/actions/domains/": () => problemResponse(403),
        "/sources/status": () => problemResponse(403),
      },
    });
    await waitFor(() => expect(fetchImpl.mock.calls.length).toBeGreaterThanOrEqual(4));
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(nav.querySelector('[data-slot="task-count"]')).toBeNull();
    expect(within(nav).queryByText("0")).toBeNull();
  });

  it("issues no read for a task the caller cannot see", async () => {
    const fetchImpl = renderRail({
      items: ITEMS.filter((i) => !i.to.startsWith("/admin") && i.to !== "/review"),
      replies: {},
    });
    // Let any enabled query fire.
    await new Promise((resolve) => setTimeout(resolve, 100));
    const urls = fetchImpl.mock.calls.map(([input]) => String(input));
    expect(urls.filter((u) => u.includes("/sources/status"))).toEqual([]);
    expect(urls.filter((u) => u.includes("/review/domains/"))).toEqual([]);
    expect(urls.filter((u) => u.includes("/actions/domains/"))).toEqual([]);
  });

  it("hides tasks whose page is not in the model", () => {
    renderRail({ items: ITEMS.filter((i) => !i.to.startsWith("/admin")), replies: {} });
    expect(screen.queryByRole("link", { name: /Connect sources/ })).toBeNull();
    expect(screen.getAllByRole("link")).toHaveLength(4);
  });
});
