import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { ResizeObserverStub, costResponse, response, series, known, setupPage } from "./fixtures";

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const BODIES = {
  cost: costResponse(),
  latency: response("latency", {
    analytics: { state: "disabled", reason: "adapter not configured" },
    series: [series({ key: "p95", label: "p95 latency", unit: "ms", total: known(120) })],
  }),
  errors: response("errors", {
    series: [series({ key: "error_rate", label: "Error rate", unit: "ratio", total: known(0) })],
  }),
  coverage: response("coverage", {
    analytics: { state: "delayed", reason: "ingest lag" },
    series: [series({ key: "coverage", label: "Coverage", unit: "ratio", total: known(0.9) })],
  }),
};

describe.each([
  ["/dashboards/cost?domain_id=dom-1", "Cost"],
  ["/dashboards/latency?domain_id=dom-1", "Latency"],
  ["/dashboards/coverage?domain_id=dom-1", "Coverage"],
])("%s", (path, title) => {
  it("has no axe violations", async () => {
    const { container } = setupPage(path, BODIES);
    await screen.findAllByTestId("lag-indicator");
    const results = await axe(container);
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeTruthy();
  });

  it("is keyboard navigable", async () => {
    setupPage(path, BODIES);
    await screen.findAllByTestId("lag-indicator");
    // The help popover brings Tabster focus sentinels that make jsdom Tab presses land on <body>,
    // so this checks what makes a control reachable: a labelled help button, focusable filters
    // and a focusable named data region (the browser specs walk the real Tab order).
    expect(screen.getByRole("button", { name: "About these figures" })).toBeTruthy();
    expect(screen.queryByLabelText("Domain")).toBeNull();
    for (const label of ["Days", "Grain"]) {
      const select = screen.getByLabelText(label);
      select.focus();
      expect(document.activeElement).toBe(select);
      expect(select.tabIndex).toBeGreaterThanOrEqual(0);
    }
    const region = screen.getAllByRole("region", { name: /data table/ })[0] as HTMLElement;
    region.focus();
    expect(document.activeElement).toBe(region);
  });
});

describe("controls and errors", () => {
  it("requests the contract path with the domain as a path segment, days and grain", async () => {
    const { fetchImpl } = setupPage("/dashboards/cost?domain_id=dom-1&days=7&grain=hour", BODIES);
    await screen.findAllByTestId("lag-indicator");
    const url = new URL(String(fetchImpl.mock.calls[0]?.[0]));
    expect(url.pathname).toBe("/api/v1/dashboards/domains/dom-1/cost");
    expect(url.searchParams.has("domain_id")).toBe(false);
    expect(url.searchParams.get("days")).toBe("7");
    expect(url.searchParams.get("grain")).toBe("hour");
  });

  it("changing the grain to hour clamps days to 14", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setupPage("/dashboards/cost?domain_id=dom-1&days=60", BODIES);
    await screen.findAllByTestId("lag-indicator");
    await user.selectOptions(screen.getByLabelText("Grain"), "hour");
    await waitFor(() => {
      const last = new URL(String(fetchImpl.mock.calls.at(-1)?.[0]));
      expect(last.searchParams.get("days")).toBe("14");
      expect(last.searchParams.get("grain")).toBe("hour");
    });
  });

  it("asks for a domain and makes no request when none is selected", () => {
    const { fetchImpl } = setupPage("/dashboards/cost", BODIES);
    expect(screen.getByTestId("domain-required")).toBeTruthy();
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("renders the forbidden state on 403", async () => {
    setupPage("/dashboards/cost?domain_id=dom-1", 403);
    await screen.findByTestId("forbidden-state");
  });

  it("renders an error state, not empty data, on 503", async () => {
    setupPage("/dashboards/cost?domain_id=dom-1", 503);
    await screen.findByTestId("error-state");
    expect(screen.queryByTestId("series-block")).toBeNull();
  });
});
