import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import {
  ResizeObserverStub,
  costResponse,
  response,
  series,
  setupPage,
  unknownMetric,
} from "./fixtures";

// PRP-142 item 7: page top, KPI tile states and empty states with a next step.

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const LATENCY = response("latency", {
  series: [
    series({
      key: "p95",
      label: "Latency p95",
      unit: "ms",
      total: unknownMetric(),
      points: [{ t: "2026-10-18", value: unknownMetric() }],
    }),
  ],
});

describe("dashboard page top", () => {
  it("has one summary sentence of at most 160 characters and a help button", async () => {
    setupPage("/dashboards/cost?domain_id=dom-1", { cost: costResponse() });
    await screen.findAllByTestId("lag-indicator");
    const summary = document.querySelector('[data-slot="page-summary"]');
    expect((summary?.textContent ?? "").length).toBeGreaterThan(0);
    expect((summary?.textContent ?? "").length).toBeLessThanOrEqual(160);
    expect(screen.getByRole("button", { name: "About these figures" })).toBeTruthy();
  });

  it("explains in the help popover that missing data is never shown as 0", async () => {
    const user = userEvent.setup();
    setupPage("/dashboards/cost?domain_id=dom-1", { cost: costResponse() });
    await screen.findAllByTestId("lag-indicator");
    await user.click(screen.getByRole("button", { name: "About these figures" }));
    expect(await screen.findByText(/never shown as 0/)).toBeTruthy();
  });
});

describe("dashboard KPI tiles", () => {
  it("shows No data yet with a link to Connectors for an unknown total, never the word unknown", async () => {
    setupPage("/dashboards/latency?domain_id=dom-1", {
      latency: LATENCY,
      errors: response("errors"),
    });
    await screen.findAllByTestId("lag-indicator");
    const tile = document.querySelector('[data-slot="kpi-card"][data-state="no-data"]');
    expect(tile).not.toBeNull();
    const view = within(tile as HTMLElement);
    expect(view.getByText("No data yet")).toBeTruthy();
    expect(view.getByRole("link").getAttribute("href")).toBe("/admin/sources/connectors");
    for (const kpi of document.querySelectorAll('[data-slot="kpi-card"]')) {
      expect(kpi.textContent).not.toMatch(/unknown/i);
    }
  });

  it("shows a known total as a value and a real 0 as 0", async () => {
    setupPage("/dashboards/cost?domain_id=dom-1", { cost: costResponse() });
    await screen.findAllByTestId("lag-indicator");
    expect(document.querySelectorAll('[data-slot="kpi-card"][data-state="value"]').length).toBe(2);
  });

  it("shows a skeleton tile while the request is pending", () => {
    setupPage("/dashboards/cost?domain_id=dom-1", { cost: costResponse() });
    expect(document.querySelector('[data-slot="kpi-card"][data-state="loading"]')).not.toBeNull();
  });

  it("shows Could not load with Retry on a failed request", async () => {
    setupPage("/dashboards/cost?domain_id=dom-1", 503);
    const error = await screen.findByTestId("error-state");
    expect(within(error).getByText("Could not load")).toBeTruthy();
    expect(within(error).getByRole("button", { name: "Retry" })).toBeTruthy();
  });
});

describe("dashboard empty states", () => {
  it("links the domain prompt to the overview", () => {
    setupPage("/dashboards/cost", { cost: costResponse() });
    const box = screen.getByTestId("domain-required");
    expect(within(box).getByRole("link").getAttribute("href")).toBe("/");
  });
});
