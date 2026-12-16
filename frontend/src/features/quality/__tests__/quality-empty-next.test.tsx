import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { renderWithFakeApi } from "../../map/__tests__/emptyNextSupport";
import { qualityRoutes } from "../routes";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

/** A response with nothing in it and no estimable pilot rate. */
const EMPTY_QUALITY = {
  trends: [],
  coverage: [],
  drift_alerts: [],
  missing_labels: { judged: null, labelled: null, missing: null },
  pilot_grounded_rate: {
    value: null,
    lower: null,
    upper: null,
    level: null,
    n: 0,
    method: "not_estimable",
    target: 0.9,
    target_label: "pilot-set target: at least 90%",
  },
};

describe("quality page next steps", () => {
  it("names the next step when no domain is chosen", async () => {
    renderWithFakeApi(qualityRoutes, "/quality", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("links every empty region to evaluation results", async () => {
    renderWithFakeApi(qualityRoutes, "/quality?domain_id=dom-1", (url) =>
      url.pathname.includes("/quality") ? EMPTY_QUALITY : {},
    );
    const trends = await screen.findByTestId("trends-empty");
    expect(
      await within(trends).findByRole("link", { name: "Open evaluation results" }),
    ).toHaveAttribute("href", "/evaluations");
    const drift = screen.getByTestId("drift-empty");
    expect(within(drift).getByRole("link", { name: "Review evaluation results" })).toHaveAttribute(
      "href",
      "/evaluations",
    );
  });

  it("never prints the word unknown in a KPI tile; missing figures say No data yet", async () => {
    renderWithFakeApi(qualityRoutes, "/quality?domain_id=dom-1", (url) =>
      url.pathname.includes("/quality") ? EMPTY_QUALITY : {},
    );
    await screen.findByTestId("trends-empty");
    const tiles = document.querySelectorAll('[data-slot="kpi-card"]');
    expect(tiles.length).toBe(4);
    for (const tile of tiles) expect(tile.textContent?.toLowerCase()).not.toContain("unknown");
    expect(document.querySelectorAll('[data-slot="kpi-card"][data-state="no-data"]').length).toBe(
      2,
    );
  });

  it("shows tiles as loading, not as a value, while the request is pending", () => {
    renderWithFakeApi(qualityRoutes, "/quality?domain_id=dom-1", () => ({}));
    const tiles = document.querySelectorAll('[data-slot="kpi-card"]');
    expect(tiles.length).toBe(4);
    for (const tile of tiles) expect(tile.getAttribute("data-state")).toBe("loading");
  });
});
