import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { KPI_TILE_STATES, isMissingKpiValue, resolveKpiState } from "./KpiTile";
import { EmptyState, EmptyStateWithNext, KpiCard } from "./index";
import { TEST_LAYOUTS, TEST_MODES, renderInLayout, resetLayoutStore } from "./layoutTestSupport";

afterEach(() => {
  cleanup();
  resetLayoutStore();
});

describe("KpiCard states", () => {
  it("lists the four states", () => {
    expect([...KPI_TILE_STATES]).toEqual(["value", "loading", "no-data", "error"]);
  });

  it("value: shows the value, including a real 0", () => {
    const { container } = renderInLayout("briefing", "light", <KpiCard label="Agents" value={0} />);
    expect(container.querySelector('[data-slot="kpi-value"]')?.textContent).toBe("0");
    expect(container.querySelector('[data-slot="kpi-card"]')?.getAttribute("data-state")).toBe(
      "value",
    );
  });

  it("loading: shows a skeleton, no value and no text that says unavailable or unknown", () => {
    const { container } = renderInLayout(
      "briefing",
      "light",
      <KpiCard label="Spend" state="loading" value="$5" />,
    );
    expect(container.querySelector('[data-slot="kpi-skeleton"]')).not.toBeNull();
    expect(container.querySelector('[data-slot="kpi-value"]')).toBeNull();
    expect(container.textContent).not.toMatch(/unknown|unavailable|\$5/i);
    expect(container.querySelector('[data-slot="kpi-card"]')?.getAttribute("aria-busy")).toBe(
      "true",
    );
  });

  it("no-data: says No data yet and links to the next step", () => {
    renderInLayout(
      "briefing",
      "light",
      <KpiCard label="Coverage" state="no-data" next={{ label: "Connect a source", to: "/c" }} />,
    );
    expect(screen.getByText("No data yet")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Connect a source" }).getAttribute("href")).toBe("/c");
  });

  it("no-data without a next step shows the words only", () => {
    renderInLayout("briefing", "light", <KpiCard label="Coverage" state="no-data" />);
    expect(screen.getByText("No data yet")).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("error: says Could not load and Retry calls the handler", () => {
    const onRetry = vi.fn();
    renderInLayout(
      "briefing",
      "light",
      <KpiCard label="Violations" state="error" onRetry={onRetry} />,
    );
    expect(screen.getByText("Could not load")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("error without a handler has no Retry button", () => {
    renderInLayout("briefing", "light", <KpiCard label="Violations" state="error" />);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});

describe("a missing value is never rendered", () => {
  const MISSING: readonly unknown[] = [undefined, null, "", "  ", "unknown", "Unknown", false];
  for (const missing of MISSING) {
    it(`value ${JSON.stringify(missing) ?? "undefined"} renders as no data, not the word and not 0`, () => {
      const { container } = renderInLayout(
        "briefing",
        "light",
        <KpiCard label="Spend" value={missing as never} />,
      );
      const card = container.querySelector('[data-slot="kpi-card"]');
      expect(card?.getAttribute("data-state")).toBe("no-data");
      expect(card?.textContent).toContain("No data yet");
      expect(card?.textContent).not.toMatch(/unknown/i);
      expect(card?.textContent).not.toMatch(/(^|[^a-z])0([^0-9]|$)/);
    });
  }

  it("explicit state=value with the legacy word still renders no data", () => {
    expect(resolveKpiState("value", "unknown")).toBe("no-data");
    expect(resolveKpiState(undefined, 0)).toBe("value");
    expect(resolveKpiState("loading", "$1")).toBe("loading");
    expect(isMissingKpiValue(0)).toBe(false);
    expect(isMissingKpiValue("0")).toBe(false);
  });
});

describe("every state in every layout and mode", () => {
  for (const layoutId of TEST_LAYOUTS) {
    for (const mode of TEST_MODES) {
      it(`${layoutId} / ${mode}`, () => {
        const { container } = renderInLayout(
          layoutId,
          mode,
          <>
            <KpiCard label="A" value="1" />
            <KpiCard label="B" state="loading" />
            <KpiCard label="C" state="no-data" />
            <KpiCard label="D" state="error" />
          </>,
        );
        const states = [...container.querySelectorAll('[data-slot="kpi-card"]')].map((el) =>
          el.getAttribute("data-state"),
        );
        expect(states).toEqual(["value", "loading", "no-data", "error"]);
        expect(container.textContent).not.toMatch(/unknown/i);
      });
    }
  }
});

describe("EmptyStateWithNext", () => {
  it("renders a link when given next", () => {
    renderInLayout(
      "briefing",
      "light",
      <EmptyStateWithNext title="No policies" next={{ label: "Add a policy", to: "/p" }} />,
    );
    expect(screen.getByRole("link", { name: "Add a policy" }).getAttribute("href")).toBe("/p");
  });

  it("renders words when given nextText", () => {
    renderInLayout(
      "briefing",
      "light",
      <EmptyStateWithNext title="No sources" nextText="Ask an administrator to connect one." />,
    );
    expect(screen.getByText("Ask an administrator to connect one.")).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("without a next step is a type error (checked by tsc)", () => {
    // @ts-expect-error a next step is required: neither `next` nor `nextText`
    const missing = <EmptyStateWithNext title="Nothing" />;
    const props = { title: "Nothing", next: { label: "a", to: "/a" }, nextText: "b" };
    // @ts-expect-error giving both is also refused
    const both = <EmptyStateWithNext {...props} />;
    expect(missing.type).toBe(EmptyStateWithNext);
    expect(both.type).toBe(EmptyStateWithNext);
  });

  it("renders no next step for an empty or blank nextText, and warns in development", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    for (const blank of ["", "   "]) {
      const { container, unmount } = renderInLayout(
        "briefing",
        "light",
        <EmptyStateWithNext title="No sources" nextText={blank} />,
      );
      expect(container.querySelector('[data-slot="empty-next-text"]')).toBeNull();
      expect(container.querySelector('[data-slot="empty-next"]')).toBeNull();
      expect(container.querySelector('[data-slot="empty-state"]')?.textContent).toBe("No sources");
      unmount();
    }
    expect(warn).toHaveBeenCalledTimes(2);
    warn.mockRestore();
  });

  it("the old EmptyState keeps its signature and output for existing callers", () => {
    const { container } = renderInLayout("briefing", "light", <EmptyState title="Nothing" />);
    expect(container.querySelector('[data-slot="empty-state"]')?.textContent).toBe("Nothing");
  });
});
