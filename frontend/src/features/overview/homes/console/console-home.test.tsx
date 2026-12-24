import { MsalProvider } from "@azure/msal-react";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../../api/index.js";
import { createStubMsalInstance } from "../../../../../tests/e2e-support/stubMsal";
import { accountWith, stubResizeObserver } from "../../../../app/test-support";
import type { Series } from "../../../dashboards/types";
import type { SourceState, SourceStatusEntry } from "../../../source-status/types";
import { ConsoleHome } from "./ConsoleHome";
import { firstRunSteps, percentText, progressText, spendChange } from "./consoleData";

beforeAll(stubResizeObserver);
afterEach(cleanup);

const DOMAIN = ["commercial", "t", "sandbox", "domain", "finance"].join(":");
const KEYS = ["foundry", "apim_gateway", "billing", "azure_monitor_telemetry"] as const;

function entries(states: readonly SourceState[]): SourceStatusEntry[] {
  return KEYS.map((source, i) => ({
    source,
    state: states[i] ?? "not_connected",
    last_success_at: null,
    available: true,
  }));
}

const known = (v: number) => ({ value: v, status: "known", complete: true, price_version: null });

function costSeries(values: readonly number[]): Series {
  return {
    key: "usd-invoiced",
    label: "Cost",
    kind: "invoiced",
    unit: "currency",
    currency: "USD",
    total: known(values.reduce((a, b) => a + b, 0)),
    points: values.map((v, i) => ({
      t: `2026-12-${String(i + 1).padStart(2, "0")}T00:00:00Z`,
      value: known(v),
    })),
  } as Series;
}

type Responder = (pathname: string) => Response | undefined;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function homeFetch(sources: SourceStatusEntry[], overrides: Responder = () => undefined) {
  return vi.fn<typeof fetch>((input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const { pathname } = new URL(raw);
    const custom = overrides(pathname);
    if (custom !== undefined) return Promise.resolve(custom);
    if (pathname === "/api/v1/sources/status") return Promise.resolve(json({ sources }));
    if (pathname.endsWith("/cost")) {
      return Promise.resolve(json({ series: [costSeries([10, 10, 10, 20, 20, 20, 30])] }));
    }
    if (pathname.endsWith("/viewport")) {
      return Promise.resolve(
        json({ coverage: { state: "complete", lag_seconds: 0, as_of: null } }),
      );
    }
    if (pathname.includes("/reports")) {
      return Promise.resolve(json({ items: [{ id: "r1", title: "Weekly cost review" }] }));
    }
    if (pathname.includes("/review/")) {
      return Promise.resolve(json({ items: [{ id: "a" }, { id: "b" }] }));
    }
    return Promise.resolve(json({ items: [] }));
  });
}

function renderHome(fetchImpl: typeof fetch) {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const account = accountWith("home-console", ["Admin"]);
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  const msal = {
    ...base,
    getAllAccounts: () => [account],
    getActiveAccount: () => account,
  } as unknown as Parameters<typeof MsalProvider>[0]["instance"];
  return render(
    <MsalProvider instance={msal}>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[`/?domain_id=${encodeURIComponent(DOMAIN)}`]}>
          <ConsoleHome />
        </MemoryRouter>
      </QueryProvider>
    </MsalProvider>,
  );
}

describe("Console home: first run", () => {
  it("shows the numbered steps and the progress line with no source connected", async () => {
    const fetchImpl = homeFetch(entries([]));
    renderHome(fetchImpl);
    expect(await screen.findByTestId("first-run-progress")).toHaveProperty(
      "textContent",
      "0 of 4 sources connected",
    );
    const steps = screen.getByRole("list", { name: "First steps" });
    expect(within(steps).getAllByRole("listitem")).toHaveLength(4);
    const connect = within(steps).getByRole("link", { name: "Connect Foundry" });
    expect(connect.getAttribute("href")).toBe("/admin/sources/connectors");
    // No empty charts or KPI strip instead of the steps, and no domain read was made.
    expect(screen.queryByTestId("console-kpi-strip")).toBeNull();
    const paths = fetchImpl.mock.calls.map(([i]) => new URL(String(i)).pathname);
    expect(paths.filter((p) => p.includes("/dashboards/"))).toEqual([]);
  });

  it("still shows it with one source connected, and moves the next step on", async () => {
    renderHome(homeFetch(entries(["connected"])));
    expect(await screen.findByTestId("first-run-progress")).toHaveProperty(
      "textContent",
      "1 of 4 sources connected",
    );
    const steps = screen.getByRole("list", { name: "First steps" });
    const items = within(steps).getAllByRole("listitem");
    expect(items[0]?.getAttribute("data-status")).toBe("done");
    expect(items[1]?.getAttribute("data-status")).toBe("active");
  });
});

describe("Console home: running estate", () => {
  const CONNECTED = entries(["connected", "connected", "connected", "not_connected"]);

  it("shows the KPI strip with a sparkline, spend, sources, changes and activity", async () => {
    renderHome(homeFetch(CONNECTED));
    await waitFor(() =>
      expect(screen.getByTestId("kpi-cost").getAttribute("data-state")).toBe("value"),
    );
    const spend = screen.getByTestId("kpi-cost");
    expect(within(spend).getByText("$120.00")).toBeTruthy();
    expect(spend.querySelector("[data-slot=kpi-sparkline]")).not.toBeNull();
    expect(screen.queryByTestId("first-run-progress")).toBeNull();
    expect(await screen.findByTestId("console-daily-spend")).toBeTruthy();
    const sources = await screen.findByTestId("console-sources");
    expect(within(sources).getAllByTestId("source-row")).toHaveLength(4);
    const changes = await screen.findByTestId("console-changes");
    // 20+20+30 against 10+10+20 over the last six days (70 against 40).
    expect(await within(changes).findByText(/\+75%/)).toBeTruthy();
    expect(
      await within(await screen.findByTestId("console-activity")).findByText("Weekly cost review"),
    ).toBeTruthy();
  });

  it("lists attention items with exactly one link each and counts unreadable reads", async () => {
    const withFailing = entries(["connected", "failing", "connected", "connected"]);
    renderHome(
      homeFetch(withFailing, (p) =>
        p.includes("/actions/") ? json({ status: 403 }, 403) : undefined,
      ),
    );
    const panel = await screen.findByTestId("console-attention");
    await waitFor(() => expect(within(panel).getAllByTestId("attention-item").length).toBe(2));
    for (const item of within(panel).getAllByTestId("attention-item")) {
      expect(within(item).getAllByRole("link")).toHaveLength(1);
    }
    expect(within(panel).getByText("2 items wait for review")).toBeTruthy();
    expect(within(panel).getByText("API Management gateways is failing")).toBeTruthy();
    // The two action reads were forbidden: left out, and said so.
    expect((await within(panel).findByTestId("attention-unavailable")).textContent).toBe(
      "2 of 4 checks could not be loaded.",
    );
  });

  it("never shows the word unknown or the canonical domain id as text", async () => {
    const { container } = renderHome(
      homeFetch(CONNECTED, (p) =>
        p.endsWith("/viewport")
          ? json({ coverage: { state: "unknown", lag_seconds: null, as_of: null } })
          : undefined,
      ),
    );
    const map = await screen.findByTestId("kpi-map");
    await waitFor(() => expect(map.getAttribute("data-state")).toBe("no-data"));
    expect(within(map).getByText("No data yet")).toBeTruthy();
    expect(within(map).getByRole("link", { name: "Connect a source" })).toBeTruthy();
    expect(container.textContent?.toLowerCase()).not.toContain("unknown");
    expect(container.textContent).not.toContain(DOMAIN);
  });

  it("shows Could not load with Retry for a failed read and retries it", async () => {
    const user = userEvent.setup();
    let failing = true;
    renderHome(
      homeFetch(CONNECTED, (p) =>
        p.includes("/review/") && failing ? json({ status: 500 }, 500) : undefined,
      ),
    );
    const review = await screen.findByTestId("kpi-review");
    await waitFor(() => expect(review.getAttribute("data-state")).toBe("error"));
    failing = false;
    await user.click(within(review).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(review.getAttribute("data-state")).toBe("value"));
    expect(within(review).getByText("2")).toBeTruthy();
  });
});

describe("console data helpers", () => {
  it("computes the change over the last six known days and refuses gaps", () => {
    const s = costSeries([10, 10, 10, 20, 20, 20]);
    expect(spendChange(s)).toEqual({ recent: 60, previous: 30, percent: 100 });
    expect(spendChange(costSeries([1, 2, 3]))).toBeNull();
    const gap = costSeries([10, 10, 10, 20, 20, 20]);
    const points = gap.points.map((p, i) =>
      i === 4 ? { ...p, value: { ...p.value, value: null, status: "unknown" as const } } : p,
    );
    expect(spendChange({ ...gap, points })).toBeNull();
    expect(percentText(null)).toBe("new spend");
    expect(percentText(-4)).toBe("-4%");
    expect(percentText(0)).toBe("0%");
  });

  it("derives the four steps and the progress line from source states", () => {
    const steps = firstRunSteps(entries(["connected", "not_connected", "not_connected"]));
    expect(steps.map((s) => s.status)).toEqual(["done", "active", "optional", "optional"]);
    expect(progressText(entries(["connected", "connected_no_data"]))).toBe(
      "2 of 4 sources connected",
    );
    expect(firstRunSteps(entries([]))[1]?.status).toBe("later");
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

describe("Console home: prices", () => {
  it("marks synthetic spend and says some calls have no price", async () => {
    renderHome(
      homeFetch(entries(["connected", "connected", "connected", "connected"]), (path) =>
        path.endsWith("/cost") ? json({ series: PRICE_SERIES }) : undefined,
      ),
    );
    expect(
      await screen.findByRole("group", {
        name: "Spend, last 7 days (USD, estimated), synthetic price list, not real prices",
      }),
    ).toBeTruthy();
    expect(screen.getAllByRole("note", { name: "Some calls have no price" })).toHaveLength(2);
    expect(screen.queryByRole("link", { name: "Connect billing" })).toBeNull();
  });
});
