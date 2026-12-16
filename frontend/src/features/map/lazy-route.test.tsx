import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

// sigma crashes jsdom on import: the renderer is mocked by path, and counts how often it is loaded.
const loads = vi.hoisted(() => ({ renderer: 0, pageGate: null as null | (() => void) }));
vi.mock("./renderer", () => {
  loads.renderer += 1;
  return { createMapRenderer: vi.fn() };
});
// The page is held back until the test opens the gate, so the loading state is observable.
vi.mock("./MapPage", async () => {
  await new Promise<void>((resolve) => {
    loads.pageGate = resolve;
  });
  return { MapPage: () => <h1>Estate map page</h1> };
});

import { mapRoutes } from "./routes";

afterEach(() => cleanup());

describe("lazy /map route", () => {
  it("keeps its path and does not hold the page element eagerly", () => {
    expect(mapRoutes).toHaveLength(1);
    expect(mapRoutes[0]?.path).toBe("map");
    expect(mapRoutes[0]?.element).toBeUndefined();
    expect(typeof mapRoutes[0]?.lazy).toBe("function");
  });

  it("shows a loading state, then the page", async () => {
    const router = createMemoryRouter(mapRoutes, { initialEntries: ["/map"] });
    render(<RouterProvider router={router} />);
    expect(await screen.findByTestId("map-route-loading")).toBeInTheDocument();
    expect(screen.queryByText("Estate map page")).not.toBeInTheDocument();
    for (let i = 0; i < 50 && loads.pageGate === null; i++) {
      await new Promise((r) => setTimeout(r, 10));
    }
    loads.pageGate?.();
    expect(await screen.findByText("Estate map page")).toBeInTheDocument();
    expect(screen.queryByTestId("map-route-loading")).not.toBeInTheDocument();
  });
});

describe("light entry of the map feature", () => {
  it("does not import the renderer (sigma) or the page when imported", async () => {
    vi.resetModules();
    const before = loads.renderer;
    const entry = await import("./index");
    expect(entry.mapRoutes).toBeDefined();
    expect(entry.EstateMap).toBeDefined();
    expect(entry.MAP_PATH).toBe("/map");
    expect(loads.renderer).toBe(before);
  });
});
