import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { renderWithFakeApi } from "../../map/__tests__/emptyNextSupport";
import { recommendationRoutes } from "../routes";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

describe("recommendations next steps", () => {
  it("list: names the next step when no domain is chosen", async () => {
    renderWithFakeApi(recommendationRoutes, "/recommendations", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("list: an empty list links to the coverage dashboard", async () => {
    renderWithFakeApi(recommendationRoutes, "/recommendations?domain_id=dom-1", (url) =>
      url.pathname.includes("/recommendations") ? { items: [], next_cursor: null } : {},
    );
    const box = await screen.findByTestId("empty-state");
    expect(await within(box).findByRole("link", { name: "Check data coverage" })).toHaveAttribute(
      "href",
      "/dashboards/coverage",
    );
  });

  it("detail: a missing recommendation id links back to the list", async () => {
    renderWithFakeApi(recommendationRoutes, "/recommendations/detail?domain_id=dom-1", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(
      within(box).getByRole("link", { name: "Open the recommendations list" }),
    ).toHaveAttribute("href", "/recommendations?domain_id=dom-1");
  });

  it("detail: tiles are loading while the record is pending, never the word unknown", () => {
    renderWithFakeApi(
      recommendationRoutes,
      "/recommendations/detail?domain_id=dom-1&recommendation_id=r1",
      () => ({}),
    );
    const tiles = document.querySelectorAll('[data-slot="kpi-card"]');
    expect(tiles.length).toBe(3);
    for (const tile of tiles) expect(tile.getAttribute("data-state")).toBe("loading");
  });

  it("find: names the next step when no domain is chosen", async () => {
    renderWithFakeApi(recommendationRoutes, "/recommendations/find", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("find: the page top is one sentence with the caveat in help", async () => {
    renderWithFakeApi(recommendationRoutes, "/recommendations/find?domain_id=dom-1", () => ({}));
    await screen.findByTestId("match-task-input");
    expect(document.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "Describe a task and get a ranked list of the agents and tools that fit it.",
    );
    expect(screen.getByRole("button", { name: "About Find an agent" })).toBeInTheDocument();
  });
});
