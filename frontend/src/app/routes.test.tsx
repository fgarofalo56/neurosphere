import { cleanup, render, screen } from "@testing-library/react";
import { isValidElement } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../api/index.js";
import { HomeSwitch } from "../features/overview/homes/HomeSwitch";
import { overviewRoutes } from "../features/overview/routes";
import { createAppRoutes } from "./routes";

afterEach(cleanup);

/** The shell reads the caller's derived access; here the API answers nothing useful (404). */
function renderAt(path: string, options?: Parameters<typeof createAppRoutes>[0]) {
  const router = createMemoryRouter(createAppRoutes(options), { initialEntries: [path] });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl: () => Promise.resolve(new Response("{}", { status: 404 })),
    maxRetries: 0,
  });
  return render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
}

describe("createAppRoutes", () => {
  it("renders home inside the layout with a navigation slot", () => {
    renderAt("/");
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "NeuroSphere" })).toBeTruthy();
  });

  it("serves the index route through HomeSwitch, which renders the classic home today", () => {
    const element = overviewRoutes.find((r) => r.index === true)?.element;
    expect(isValidElement(element) ? element.type : null).toBe(HomeSwitch);
    renderAt("/");
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "NeuroSphere", level: 1 })).toBeTruthy();
  });

  it("renders a not-found page for unknown paths", () => {
    renderAt("/nope");
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
  });

  it("accepts extra routes and nav items through the registration seam", () => {
    renderAt("/ws", {
      extraRoutes: [{ path: "ws", element: <h1>Workspace</h1> }],
      navItems: [
        { to: "/", label: "Home" },
        { to: "/ws", label: "Workspace" },
      ],
    });
    expect(screen.getByRole("heading", { name: "Workspace" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Workspace" })).toBeTruthy();
  });

  it("contains a throwing route inside the error boundary, keeping the navigation", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    function Bomb(): never {
      throw new Error("route failed");
    }
    renderAt("/bomb", { extraRoutes: [{ path: "bomb", Component: Bomb }] });
    expect(screen.getByRole("alert").textContent).toContain("Something went wrong");
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeTruthy();
    vi.restoreAllMocks();
  });
});
