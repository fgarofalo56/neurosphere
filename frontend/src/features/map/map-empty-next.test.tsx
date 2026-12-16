import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { emptyViewport, renderWithFakeApi } from "./__tests__/emptyNextSupport";
import { MapPage } from "./MapPage";

// sigma is isolated behind ./renderer; jsdom has no WebGL.
vi.mock("./renderer", () => ({
  createMapRenderer: vi.fn(() => ({
    fit: vi.fn(),
    update: vi.fn(),
    setEdgeOffset: vi.fn(),
    select: vi.fn(),
    centreOn: vi.fn(),
    setImpact: vi.fn(),
    setReducedMotion: vi.fn(),
    kill: vi.fn(),
  })),
}));
vi.mock("../../auth/token", () => ({ getToken: vi.fn(() => Promise.resolve("test-token")) }));

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const routes = [{ path: "/map", Component: MapPage }];

describe("map page next steps", () => {
  it("names the next step when no domain is chosen", async () => {
    renderWithFakeApi(routes, "/map", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(within(box).getByText(/domain picker/)).toBeInTheDocument();
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("links an empty map to the catalog and offers the table view", async () => {
    renderWithFakeApi(routes, "/map?domain_id=d1", (url) =>
      url.pathname.endsWith("/viewport") ? emptyViewport("d1") : {},
    );
    const box = await screen.findByTestId("empty-state");
    const link = await within(box).findByRole("link", { name: "Browse the catalog" });
    expect(link).toHaveAttribute("href", "/catalog");
    expect(screen.getByRole("link", { name: "View as table" })).toHaveAttribute(
      "href",
      "/map/table?domain_id=d1",
    );
  });

  it("keeps the page top to one sentence and moves the caveats into help", async () => {
    renderWithFakeApi(routes, "/map?domain_id=d1", (url) =>
      url.pathname.endsWith("/viewport") ? emptyViewport("d1") : {},
    );
    await screen.findByTestId("empty-state");
    expect(screen.getByRole("heading", { level: 1, name: "Live map" })).toBeInTheDocument();
    expect(document.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "See which agents use which models, tools and data in this domain.",
    );
    expect(screen.queryByText(/Pseudonyms are shown exactly/)).toBeNull();
    expect(screen.getByRole("button", { name: "About the live map" })).toBeInTheDocument();
  });
});
