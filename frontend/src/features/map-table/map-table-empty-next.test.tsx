import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { emptyViewport, renderWithFakeApi } from "../map/__tests__/emptyNextSupport";
import { mapTableRoutes } from "./routes";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

describe("map table next steps", () => {
  it("names the next step when no domain is chosen", async () => {
    renderWithFakeApi(mapTableRoutes, "/map/table", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("links an empty table to the catalog and back to the map", async () => {
    renderWithFakeApi(mapTableRoutes, "/map/table?domain_id=d1", (url) =>
      url.pathname.endsWith("/viewport") ? emptyViewport("d1") : {},
    );
    const box = await screen.findByTestId("empty-state");
    const link = await within(box).findByRole("link", { name: "Browse the catalog" });
    expect(link).toHaveAttribute("href", "/catalog");
    expect(screen.getByRole("link", { name: "View as map" })).toHaveAttribute(
      "href",
      "/map?domain_id=d1",
    );
  });

  it("shows one summary sentence under the title", async () => {
    renderWithFakeApi(mapTableRoutes, "/map/table?domain_id=d1", () => ({}));
    expect(await screen.findByRole("heading", { level: 1, name: "Map table" })).toBeInTheDocument();
    expect(document.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "The same map data as a table, for keyboard and screen reader use.",
    );
  });
});
