import { act, cleanup, screen, within } from "@testing-library/react";
import { Suspense, type ReactElement } from "react";
import { Outlet, type RouteObject } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DEFAULT_LAYOUT_ID,
  UI_LAYOUT_IDS,
  getUiLayout,
  reloadStoredTheme,
  useThemeStore,
  type LayoutId,
} from "../design-system";
import { STRINGS as SANDBOX_STRINGS } from "../features/sandbox/strings";
import { useSandboxStore } from "../features/sandbox/store";
import { MAIN_ID } from "./Shell";
import {
  HARNESS_NAV,
  HarnessLocation,
  harnessDomain,
  renderLayoutApp,
} from "./layouts/layout-test-harness";
import { LAYOUT_MODULES, getLayoutModule, selectableLayoutIds } from "./layouts/registry";
import { useShellModel } from "./layouts/shared/useShellModel";
import { stubResizeObserver } from "./test-support";

/**
 * PRP-142 shell contract: every registered layout module renders one `main#main-content`, one
 * "Primary" navigation landmark, the skip link, the sandbox banner, the domain switcher and the
 * user menu, around the routed page. Placeholder modules are rendered directly; a fake ready
 * module proves `Shell.tsx` renders whichever module is active.
 */

vi.mock("./layouts/briefing", async () => {
  const { PlaceholderShell } = await import("./layouts/shared/PlaceholderShell");
  function FakeBriefingShell(props: Parameters<typeof PlaceholderShell>[0]) {
    return (
      <div data-testid="fake-briefing-shell">
        <PlaceholderShell {...props} />
      </div>
    );
  }
  return {
    briefingLayoutModule: {
      Shell: FakeBriefingShell,
      Home: () => <h1>Briefing home</h1>,
      ready: true,
    },
  };
});

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  useSandboxStore.setState({ enabled: true });
  useThemeStore.getState().setSelectableLayouts(UI_LAYOUT_IDS);
  reloadStoredTheme();
});
afterEach(() => {
  cleanup();
  useSandboxStore.setState({ enabled: false });
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(UI_LAYOUT_IDS);
  reloadStoredTheme();
});

/** Renders one module's Shell directly with the real model, whatever its readiness. */
function directTree(id: LayoutId): RouteObject[] {
  function Host(): ReactElement {
    const model = useShellModel(HARNESS_NAV);
    const { Shell } = LAYOUT_MODULES[id];
    return (
      <Suspense fallback={null}>
        <Shell model={model} />
      </Suspense>
    );
  }
  return [
    {
      path: "/",
      Component: Host,
      children: [
        { path: "page", element: <HarnessLocation /> },
        { path: "*", element: <Outlet /> },
      ],
    },
  ];
}

async function expectContract(): Promise<void> {
  const mains = await screen.findAllByRole("main");
  expect(mains).toHaveLength(1);
  expect(mains[0]?.id).toBe(MAIN_ID);
  expect(mains[0]?.getAttribute("tabindex")).toBe("-1");
  // The routed page renders inside main.
  expect(within(mains[0] as HTMLElement).getByTestId("harness-location")).toBeTruthy();
  expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
  const skip = screen.getByRole("link", { name: "Skip to main content" });
  expect(skip.getAttribute("href")).toBe(`#${MAIN_ID}`);
  expect(screen.getAllByRole("region", { name: SANDBOX_STRINGS.bannerName })).toHaveLength(1);
  expect(await screen.findByRole("combobox", { name: "Domain" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /^Account:/ })).toBeTruthy();
  // The skip link moves focus to main.
  act(() => {
    skip.click();
  });
  expect(document.activeElement?.id).toBe(MAIN_ID);
}

describe("every registered layout module honours the shell contract", () => {
  it("registers a module for every layout id", () => {
    for (const id of UI_LAYOUT_IDS) expect(LAYOUT_MODULES[id]).toBeDefined();
    expect("classic" in LAYOUT_MODULES).toBe(false);
  });

  for (const id of UI_LAYOUT_IDS) {
    it(`${id}: one main, one Primary navigation, skip link, banner, domain and account`, async () => {
      renderLayoutApp({
        routeTree: directTree(id),
        domains: [harnessDomain("d:1", "One")],
      });
      await expectContract();
      // Visibility comes from the one model: a permission-gated entry is hidden in every layout.
      const nav = screen.getByRole("navigation", { name: "Primary" });
      expect(within(nav).queryByRole("link", { name: "Secret page" })).toBeNull();
      // A task rail lists tasks, not pages: its pages sit behind "Browse all pages".
      if (getUiLayout(id).navigation !== "tasks") {
        expect(within(nav).getByRole("link", { name: "Some page" })).toBeTruthy();
      }
    });
  }

  it("Shell.tsx renders the active ready module (a fake Briefing) with the same contract", async () => {
    act(() => {
      useThemeStore.getState().setSelectableLayouts(selectableLayoutIds());
      useThemeStore.getState().setLayout("briefing");
    });
    renderLayoutApp({ domains: [harnessDomain("d:1", "One")] });
    expect(screen.getByTestId("fake-briefing-shell")).toBeTruthy();
    await expectContract();
  });

  it("an unready module falls back to the default layout module", () => {
    // Registry-driven, so it holds whichever layouts are ready (briefing is a fake ready module here).
    const ids = Object.keys(LAYOUT_MODULES) as (keyof typeof LAYOUT_MODULES)[];
    for (const id of ids) {
      const expected = LAYOUT_MODULES[id].ready
        ? LAYOUT_MODULES[id]
        : LAYOUT_MODULES[DEFAULT_LAYOUT_ID];
      expect(getLayoutModule(id)).toBe(expected);
    }
    expect(selectableLayoutIds()).toEqual(ids.filter((id) => LAYOUT_MODULES[id].ready));
    expect(selectableLayoutIds()).toContain("briefing");
  });
});
