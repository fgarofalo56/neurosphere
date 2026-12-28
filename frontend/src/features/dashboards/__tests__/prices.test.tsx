import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { DashboardResponse, PriceVersion } from "../types";
import { ResizeObserverStub, known, response, series, setupPage, unknownMetric } from "./fixtures";

const roleState = vi.hoisted(() => ({ roles: ["Admin"] as string[] }));
vi.mock("../../../auth/useRoles", () => ({
  useRoles: () => ({ roles: roleState.roles, label: "", hasRoles: true }),
}));
vi.mock("../../../app/domain", () => ({
  useSelectedDomain: () => ({ domainId: "dom-1", status: "ready" }),
}));

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(() => {
  cleanup();
  roleState.roles = ["Admin"];
});

const MADE_UP: PriceVersion = { id: "pv-x", effective_date: "2026-10-01", synthetic: true };
const UNLOOKED: PriceVersion = { id: "pv-y", effective_date: "2026-10-01", synthetic: null };

function cost(pv: PriceVersion, extra: DashboardResponse["series"] = []): DashboardResponse {
  const value = { ...known(4, pv), synthetic_prices: pv.synthetic === true };
  return response("cost", {
    price_versions: [pv],
    series: [
      series({
        key: "estimated:USD",
        label: "Estimated cost (USD)",
        kind: "estimated",
        unit: "currency",
        currency: "USD",
        total: value,
        points: [{ t: "2026-10-18T00:00:00Z", value }],
      }),
      ...extra,
    ],
  });
}

const UNPRICED = series({
  key: "estimated:XXX",
  label: "Estimated cost (currency undetermined)",
  kind: "estimated",
  unit: "currency",
  currency: null,
  total: { ...unknownMetric(), complete: false },
  points: [{ t: "2026-10-18T00:00:00Z", value: { ...unknownMetric(), complete: false } }],
});

describe("synthetic price lists on the cost page", () => {
  it("says so in text on the card, the total, each point and the chart", async () => {
    setupPage("/dashboards/cost", { cost: cost(MADE_UP) });
    expect(
      await screen.findByRole("group", {
        name: "Estimated cost (USD), synthetic price list, not real prices",
      }),
    ).toBeTruthy();
    const block = screen.getByRole("group", { name: "Estimated cost (USD)" });
    // The total and the one point.
    expect(within(block).getAllByTestId("synthetic-prices")).toHaveLength(2);
    expect(
      within(block).getAllByText("price version pv-x (effective 2026-10-01), synthetic"),
    ).toHaveLength(2);
    expect(within(screen.getByTestId("chart-panel")).getByTestId("synthetic-prices")).toBeTruthy();
  });

  it("adds nothing when the flag is not known", async () => {
    setupPage("/dashboards/cost", { cost: cost(UNLOOKED) });
    expect(await screen.findAllByRole("group", { name: "Estimated cost (USD)" })).toHaveLength(2);
    expect(screen.queryByTestId("synthetic-prices")).toBeNull();
    expect(screen.queryByText(/synthetic/i)).toBeNull();
  });
});

describe("calls without a price on the cost page", () => {
  it("says so once, links an administrator to pricing and never shows XXX", async () => {
    const view = setupPage("/dashboards/cost", { cost: cost(UNLOOKED, [UNPRICED]) });
    const note = await screen.findByRole("note", { name: "Some calls have no price" });
    expect(within(note).getByRole("link", { name: "Set prices" }).getAttribute("href")).toBe(
      "/admin/pricing",
    );
    expect(screen.queryByText("No data yet")).toBeNull();
    expect(view.container.textContent).not.toContain("XXX");
    expect(view.container.textContent).not.toContain("currency undetermined");
    expect(screen.getAllByTestId("series-block")).toHaveLength(1);
  });

  it("asks a non-administrator to ask, with no link", async () => {
    roleState.roles = ["Viewer"];
    setupPage("/dashboards/cost", { cost: cost(UNLOOKED, [UNPRICED]) });
    const note = await screen.findByRole("note", { name: "Some calls have no price" });
    expect(within(note).queryByRole("link")).toBeNull();
    expect(note.textContent).toContain("Ask an administrator");
  });
});

describe("latency headline", () => {
  const p95 = (values: readonly (number | null)[]): DashboardResponse =>
    response("latency", {
      series: [
        series({
          key: "p95",
          label: "Latency p95 (ms)",
          unit: "ms",
          total: { ...unknownMetric(), complete: false },
          points: values.map((v, i) => ({
            t: `2026-10-1${String(i + 6)}T00:00:00Z`,
            value: v === null ? unknownMetric() : known(v),
          })),
        }),
      ],
    });

  it("shows the newest known day with its date, never an average", async () => {
    setupPage("/dashboards/latency", {
      latency: p95([100, 300, null]),
      errors: response("errors"),
    });
    const card = await screen.findByRole("group", {
      name: "Latency p95 (ms), latest day 2026-10-17",
    });
    expect(card.textContent).toContain("300");
    expect(card.textContent).not.toContain("200");
    expect(within(card).queryByText("No data yet")).toBeNull();
    const block = screen.getByRole("group", { name: "Latency p95 (ms)" });
    expect(block.textContent).toContain("No single figure for this range. See the chart.");
  });

  it("still says there is no data when no bucket has a value", async () => {
    setupPage("/dashboards/latency", { latency: p95([null]), errors: response("errors") });
    const groups = await screen.findAllByRole("group", { name: "Latency p95 (ms)" });
    const card = groups.find((g) => g.dataset["slot"] === "kpi-card") as HTMLElement;
    expect(within(card).getByText("No data yet")).toBeTruthy();
  });
});
