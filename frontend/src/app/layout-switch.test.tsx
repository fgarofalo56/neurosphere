import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { THEME_STORAGE_KEY, reloadStoredTheme, useThemeStore } from "../design-system";
import { MAIN_ID } from "./Shell";
import { harnessDomain, renderLayoutApp } from "./layouts/layout-test-harness";
import { selectableLayoutIds } from "./layouts/registry";
import { menuLayoutIds } from "./UserMenu";
import { stubResizeObserver } from "./test-support";

/**
 * PRP-142 item 1: switching layout swaps the shell in place. The Console module is replaced by a
 * fake whose readiness the test controls (the real one is a placeholder until item 4).
 */
const flags = vi.hoisted(() => ({ consoleReady: true }));

// This file tests the switcher with one controllable ready layout (the fake Console below). The
// real Briefing and Map modules are held unready here so the menu contents stay deterministic.
vi.mock("./layouts/briefing", () => ({
  briefingLayoutModule: { Shell: () => null, Home: () => null, ready: false },
}));
vi.mock("./layouts/map/ready", () => ({ MAP_LAYOUT_READY: false }));

vi.mock("./layouts/console", async () => {
  const { PlaceholderShell } = await import("./layouts/shared/PlaceholderShell");
  function FakeConsoleShell(props: Parameters<typeof PlaceholderShell>[0]) {
    return (
      <div data-testid="fake-console-shell">
        <PlaceholderShell {...props} />
      </div>
    );
  }
  function FakeConsoleHome() {
    return <h1>Console home</h1>;
  }
  return {
    consoleLayoutModule: {
      Shell: FakeConsoleShell,
      Home: FakeConsoleHome,
      get ready() {
        return flags.consoleReady;
      },
    },
  };
});

const FINANCE = ["commercial", "t", "sandbox", "domain", "finance"].join(":");
const OPS = ["commercial", "t", "sandbox", "domain", "ops"].join(":");
const DOMAINS = [harnessDomain(FINANCE, "Finance"), harnessDomain(OPS, "Operations")];

function registerLayouts(): void {
  act(() => {
    useThemeStore.getState().setSelectableLayouts(selectableLayoutIds());
  });
}

beforeAll(stubResizeObserver);
beforeEach(() => {
  flags.consoleReady = true;
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(["classic"]);
  reloadStoredTheme();
});
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(["classic"]);
  reloadStoredTheme();
});

async function openAccountMenu(): Promise<void> {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /^Account:/ }));
}

describe("the Layout menu group", () => {
  it("is absent while no layout but classic is ready (clarification 5)", async () => {
    flags.consoleReady = false;
    registerLayouts();
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(["classic"]);
    renderLayoutApp({ domains: DOMAINS });
    await openAccountMenu();
    expect(await screen.findByRole("menuitemradio", { name: "Light", hidden: true })).toBeTruthy();
    expect(screen.queryByText("Layout")).toBeNull();
    expect(screen.queryByRole("menuitemradio", { name: "Classic", hidden: true })).toBeNull();
    // The UI style group stays until item 12.
    expect(screen.getByText("UI style")).toBeTruthy();
  });

  it("lists only ready layouts once one besides classic is ready", async () => {
    registerLayouts();
    renderLayoutApp({ domains: DOMAINS });
    await openAccountMenu();
    const radios = (await screen.findAllByRole("menuitemradio", { hidden: true })).map(
      (r) => r.textContent,
    );
    expect(radios).toContain("Console");
    expect(radios).toContain("Classic");
    expect(radios).not.toContain("Briefing");
    expect(radios).not.toContain("Map");
  });

  it("menuLayoutIds hides the group for classic alone", () => {
    expect(menuLayoutIds(["classic"])).toEqual([]);
    expect(menuLayoutIds(["classic", "map"])).toEqual(["classic", "map"]);
  });
});

describe("switching layout", () => {
  it("swaps the shell without a reload and keeps route, query string and domain", async () => {
    registerLayouts();
    const path = `/page?domain_id=${encodeURIComponent(OPS)}&tab=two`;
    const { router, container } = renderLayoutApp({ path, domains: DOMAINS });
    const before = window.location.href;
    const location = (): string => screen.getByTestId("harness-location").textContent ?? "";
    expect(location()).toBe(path);
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Operations"));
    expect(screen.queryByTestId("fake-console-shell")).toBeNull();
    const navigations: string[] = [];
    const unsubscribe = router.subscribe((state) => navigations.push(state.location.key));

    await openAccountMenu();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("menuitemradio", { name: "Console", hidden: true }));

    expect(await screen.findByTestId("fake-console-shell")).toBeTruthy();
    expect(container.querySelector("[data-ui-layout]")?.getAttribute("data-ui-layout")).toBe(
      "console",
    );
    expect(location()).toBe(path);
    expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(OPS)}&tab=two`);
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Domain" })).toHaveTextContent("Operations"),
    );
    // No navigation happened and the document never reloaded.
    expect(navigations).toEqual([]);
    expect(window.location.href).toBe(before);
    unsubscribe();
    // Focus moves to the main landmark of the new shell.
    await waitFor(() => expect(document.activeElement?.id).toBe(MAIN_ID));
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "{}")).toMatchObject({
      layoutId: "console",
    });
  });

  it("renders the active layout's home on the index route", async () => {
    registerLayouts();
    renderLayoutApp({ path: "/", domains: DOMAINS });
    expect(screen.getByRole("heading", { name: "NeuroSphere", level: 1 })).toBeTruthy();
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(await screen.findByRole("heading", { name: "Console home" })).toBeTruthy();
    act(() => {
      useThemeStore.getState().setLayout("classic");
    });
    expect(await screen.findByRole("heading", { name: "NeuroSphere", level: 1 })).toBeTruthy();
  });

  it("does not move focus on the first render", () => {
    renderLayoutApp({ domains: DOMAINS });
    expect(document.activeElement?.id).not.toBe(MAIN_ID);
  });

  it("falls back to classic when a stored layout is not ready", () => {
    flags.consoleReady = false;
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ layoutId: "console" }));
    reloadStoredTheme();
    registerLayouts();
    renderLayoutApp({ domains: DOMAINS });
    expect(screen.queryByTestId("fake-console-shell")).toBeNull();
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Some page" })).toBeTruthy();
  });
});
