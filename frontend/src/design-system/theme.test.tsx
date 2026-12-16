import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { AppThemeProvider } from "./AppThemeProvider";
import { LogoSlot } from "./LogoSlot";
import { ThemeGallery } from "./ThemeGallery";
import { UI_LAYOUT_IDS, useUiLayout } from "./layouts";
import { useUiStyle } from "./styles";
import { THEME_STORAGE_KEY, reloadStoredTheme, useThemeStore } from "./theme-store";
import { THEME_NAMES } from "./tokens";
import type { ThemeName } from "./tokens";

beforeEach(() => {
  useThemeStore.setState({ themeName: "light" });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("theme switching", () => {
  it("switches light, dark and high-contrast at runtime without any network call", () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const locationBefore = window.location.href;
    const { container } = render(
      <AppThemeProvider>
        <ThemeGallery />
      </AppThemeProvider>,
    );
    const root = (): HTMLElement | null => container.querySelector("[data-theme]");
    expect(root()?.getAttribute("data-theme")).toBe("light");

    const labels: Record<ThemeName, string> = {
      light: "Light",
      dark: "Dark",
      "high-contrast": "High contrast",
    };
    for (const name of ["dark", "high-contrast", "light"] as const) {
      fireEvent.click(screen.getByRole("button", { name: labels[name] }));
      expect(root()?.getAttribute("data-theme")).toBe(name);
      expect(screen.getByRole("button", { name: labels[name] }).getAttribute("aria-pressed")).toBe(
        "true",
      );
    }
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(globalThis.fetch).toBe(fetchSpy);
    expect(window.location.href).toBe(locationBefore);
    vi.unstubAllGlobals();
  });

  it("store updates apply to the provider", () => {
    const { container } = render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    act(() => {
      useThemeStore.getState().setTheme("high-contrast");
    });
    expect(container.querySelector("[data-theme]")?.getAttribute("data-theme")).toBe(
      "high-contrast",
    );
  });

  it("logo slot is an empty region with no brand mark", () => {
    const { container } = render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    const slot = container.querySelector("[data-slot='logo']");
    expect(slot).not.toBeNull();
    expect(slot?.childNodes.length).toBe(0);
  });
});

// jsdom cannot resolve CSS variables or layout, so axe's color-contrast rule is inconclusive
// here. The computed-ratio test in tokens.test.ts is the real contrast guard; this check
// covers the remaining serious/critical rules (names, roles, structure) in every theme.
describe("ThemeGallery axe", () => {
  for (const name of THEME_NAMES) {
    it(`has no serious or critical violations in ${name}`, async () => {
      useThemeStore.setState({ themeName: name });
      const { container } = render(
        <AppThemeProvider>
          <ThemeGallery />
        </AppThemeProvider>,
      );
      const results = await axe(container);
      const blocking = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(blocking.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
    });
  }
});

describe("theme persistence", () => {
  beforeEach(() => {
    window.localStorage.clear();
    reloadStoredTheme();
  });

  afterEach(() => {
    window.localStorage.clear();
    reloadStoredTheme();
  });

  it("persists mode and pack under one key and restores them", () => {
    act(() => {
      useThemeStore.getState().setTheme("dark");
      useThemeStore.getState().setPack("sample-agency");
    });
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null")).toEqual({
      themeName: "dark",
      packId: "sample-agency",
    });
    useThemeStore.setState({ themeName: "light", packId: "default" });
    reloadStoredTheme();
    expect(useThemeStore.getState().themeName).toBe("dark");
    expect(useThemeStore.getState().packId).toBe("sample-agency");
  });

  it("falls back to defaults for unknown or corrupt stored values", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ packId: "x", themeName: "y" }));
    reloadStoredTheme();
    expect(useThemeStore.getState().packId).toBe("default");
    expect(useThemeStore.getState().themeName).toBe("light");
    window.localStorage.setItem(THEME_STORAGE_KEY, "{not json");
    reloadStoredTheme();
    expect(useThemeStore.getState().packId).toBe("default");
  });

  it("ignores an unknown pack id and survives storage errors", () => {
    useThemeStore.getState().setPack("not-a-pack");
    expect(useThemeStore.getState().packId).toBe("default");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    expect(() => {
      useThemeStore.getState().setTheme("dark");
    }).not.toThrow();
    expect(useThemeStore.getState().themeName).toBe("dark");
  });

  it("deployment default applies only where the user has not chosen", () => {
    useThemeStore.getState().applyDeploymentDefault({ packId: "sample-agency", themeName: "dark" });
    expect(useThemeStore.getState().packId).toBe("sample-agency");
    expect(useThemeStore.getState().themeName).toBe("dark");
    window.localStorage.clear();
    reloadStoredTheme();
    act(() => {
      useThemeStore.getState().setTheme("light");
    });
    useThemeStore.getState().applyDeploymentDefault({ themeName: "dark" });
    expect(useThemeStore.getState().themeName).toBe("light");
  });

  it("validates styleId on read and drops unknown values", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ styleId: "neon" }));
    reloadStoredTheme();
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ styleId: "ops-console" }));
    reloadStoredTheme();
    // An old styleId maps once to its layout, which supplies the style and the preferred mode.
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    expect(useThemeStore.getState().themeName).toBe("dark");
  });

  it("never rewrites a stored record that has no layoutId", () => {
    const raw = JSON.stringify({ packId: "sample-agency", themeName: "dark" });
    window.localStorage.setItem(THEME_STORAGE_KEY, raw);
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    reloadStoredTheme();
    render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console" });
    expect(setItem).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe(raw);
    expect(useThemeStore.getState().themeName).toBe("dark");
  });

  it("setLayout persists layoutId only when the user picks a layout", () => {
    act(() => {
      useThemeStore.getState().setTheme("light");
    });
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null")).toEqual({
      themeName: "light",
    });
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null")).toEqual({
      themeName: "light",
      layoutId: "console",
    });
    // The user chose a mode explicitly, so picking a layout keeps it.
    expect(useThemeStore.getState().themeName).toBe("light");
    useThemeStore.getState().setLayout("nope" as never);
    expect(useThemeStore.getState().layoutId).toBe("console");
  });

  it("picking a layout switches to its preferred mode only if the user never chose a mode", () => {
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(useThemeStore.getState().themeName).toBe("dark");
    act(() => {
      useThemeStore.getState().setLayout("briefing");
    });
    expect(useThemeStore.getState().themeName).toBe("light");
  });

  it("an old deployment defaultStyle maps to a layout, the user's choice still wins", () => {
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    // The layout supplies the mode when nobody chose one.
    expect(useThemeStore.getState().themeName).toBe("dark");
    useThemeStore.getState().applyDeploymentDefault({ styleId: "bogus" });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    act(() => {
      useThemeStore.getState().setLayout("briefing");
    });
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console" });
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
  });

  it("mode precedence is user, then deployment default, then the layout preferred mode", () => {
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console", themeName: "light" });
    expect(useThemeStore.getState().themeName).toBe("light");
    act(() => {
      useThemeStore.getState().setTheme("high-contrast");
    });
    useThemeStore.getState().applyDeploymentDefault({ themeName: "dark" });
    expect(useThemeStore.getState().themeName).toBe("high-contrast");
  });

  it("renders data-ui-style and the style context on the provider", () => {
    function Probe() {
      const s = useUiStyle();
      return <span data-testid="probe">{`${s.id}:${s.density}`}</span>;
    }
    const { container } = render(
      <AppThemeProvider>
        <Probe />
      </AppThemeProvider>,
    );
    const root = (): Element | null => container.querySelector("[data-theme]");
    expect(root()?.getAttribute("data-ui-style")).toBe("enterprise-fluent");
    expect(screen.getByTestId("probe").textContent).toBe("enterprise-fluent:comfortable");
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(root()?.getAttribute("data-ui-style")).toBe("ops-console");
    expect(screen.getByTestId("probe").textContent).toBe("ops-console:compact");
  });

  it("sets data-theme-pack on the provider", () => {
    act(() => {
      useThemeStore.getState().setPack("sample-agency");
    });
    const { container } = render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    expect(container.querySelector("[data-theme]")?.getAttribute("data-theme-pack")).toBe(
      "sample-agency",
    );
  });
});

describe("layout persistence and precedence (PRP-142)", () => {
  function stored(): unknown {
    return JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null");
  }

  function seed(record: Record<string, unknown>): void {
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify(record));
    reloadStoredTheme();
  }

  beforeEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().setSelectableLayouts(UI_LAYOUT_IDS);
    reloadStoredTheme();
  });

  afterEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().setSelectableLayouts(UI_LAYOUT_IDS);
    reloadStoredTheme();
  });

  it("with nothing stored, Briefing is the layout, in its light mode", () => {
    const state = useThemeStore.getState();
    expect(state.layoutId).toBe("briefing");
    expect(state.styleId).toBe("enterprise-fluent");
    expect(state.themeName).toBe("light");
  });

  it("seeds every layout as selectable at store creation, so the first frame is resolved", () => {
    // The store is created before any provider registers the selectable set: a stored Map
    // choice must already be the effective layout, not the default for one frame.
    expect(useThemeStore.getInitialState().selectableLayoutIds).toEqual([
      "console",
      "briefing",
      "map",
    ]);
    seed({ layoutId: "map" });
    expect(useThemeStore.getState().layoutId).toBe("map");
  });

  it("a stored classic layout (interim build) falls back to the default without an error", () => {
    seed({ layoutId: "classic", styleId: "ops-console", themeName: "light" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    expect(useThemeStore.getState().themeName).toBe("light");
    // Not rewritten until the user chooses something.
    expect(stored()).toEqual({ layoutId: "classic", styleId: "ops-console", themeName: "light" });
  });

  it("setLayout ignores unknown and unselectable layouts and writes nothing for them", () => {
    useThemeStore.getState().setSelectableLayouts(["briefing"]);
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    useThemeStore.getState().setLayout("console");
    useThemeStore.getState().setLayout("bogus" as never);
    useThemeStore.getState().setLayout("classic" as never);
    expect(setItem).not.toHaveBeenCalled();
    expect(useThemeStore.getState().layoutId).toBe("briefing");
  });

  it("setLayout stores layoutId in the ns.theme record and applies the layout's style", () => {
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(stored()).toEqual({ layoutId: "console" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    // No mode chosen: the layout's preferred mode applies.
    expect(useThemeStore.getState().themeName).toBe("dark");
    act(() => {
      useThemeStore.getState().setLayout("briefing");
    });
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    expect(useThemeStore.getState().themeName).toBe("light");
    // A chosen mode is kept across layout switches.
    act(() => {
      useThemeStore.getState().setTheme("high-contrast");
      useThemeStore.getState().setLayout("map");
    });
    expect(useThemeStore.getState().themeName).toBe("high-contrast");
    expect(stored()).toEqual({ layoutId: "map", themeName: "high-contrast" });
    // Restored after a reload.
    useThemeStore.setState({ layoutId: "briefing" });
    reloadStoredTheme();
    expect(useThemeStore.getState().layoutId).toBe("map");
  });

  it("ignores an unknown stored layoutId and drops it on the next write", () => {
    seed({ layoutId: "dashboard", themeName: "dark" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    act(() => {
      useThemeStore.getState().setPack("sample-agency");
    });
    expect(stored()).toEqual({ themeName: "dark", packId: "sample-agency" });
  });

  it("never rewrites a stored record without layoutId until the user chooses one", () => {
    const raw = JSON.stringify({ packId: "sample-agency", styleId: "ops-console" });
    window.localStorage.setItem(THEME_STORAGE_KEY, raw);
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    reloadStoredTheme();
    render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "map" });
    // The old styleId maps to Console in memory only.
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(setItem).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe(raw);
  });

  it("maps an old styleId once: ops-console to Console, enterprise-fluent to Briefing", () => {
    seed({ styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    seed({ styleId: "enterprise-fluent" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    // A stored layoutId wins over the old style.
    seed({ styleId: "ops-console", layoutId: "map" });
    expect(useThemeStore.getState().layoutId).toBe("map");
    // Choosing a mode later in the session does not switch the layout.
    seed({ styleId: "ops-console" });
    act(() => {
      useThemeStore.getState().setTheme("light");
    });
    expect(useThemeStore.getState().layoutId).toBe("console");
  });

  it("maps an old styleId only when that layout is selectable", () => {
    useThemeStore.getState().setSelectableLayouts(["briefing", "map"]);
    seed({ styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    act(() => {
      useThemeStore.getState().setSelectableLayouts(["briefing", "map", "console"]);
    });
    expect(useThemeStore.getState().layoutId).toBe("console");
  });

  it("layout precedence is user, then old style, then deployment default, then built-in", () => {
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "console" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(useThemeStore.getState().themeName).toBe("dark");
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "nope" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    act(() => {
      useThemeStore.getState().setLayout("briefing");
    });
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "map" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
  });

  it("the layout always decides the style; a stored styleId never overrides it", () => {
    seed({ layoutId: "briefing", styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
  });

  it("drops unknown ids from the selectable set and never empties it", () => {
    useThemeStore.getState().setSelectableLayouts(["bogus", "classic"]);
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(["briefing"]);
    useThemeStore.getState().setSelectableLayouts(["briefing", "console", "console", "x"]);
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(["briefing", "console"]);
  });

  it("renders data-ui-layout and the layout context, with the layout's style", () => {
    function Probe() {
      const layout = useUiLayout();
      const style = useUiStyle();
      return <span data-testid="layout-probe">{`${layout.id}:${style.id}`}</span>;
    }
    const { container } = render(
      <AppThemeProvider>
        <Probe />
      </AppThemeProvider>,
    );
    const root = (): Element | null => container.querySelector("[data-theme]");
    expect(root()?.getAttribute("data-ui-layout")).toBe("briefing");
    expect(screen.getByTestId("layout-probe").textContent).toBe("briefing:enterprise-fluent");
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    expect(root()?.getAttribute("data-ui-layout")).toBe("console");
    expect(root()?.getAttribute("data-ui-style")).toBe("ops-console");
    expect(screen.getByTestId("layout-probe").textContent).toBe("console:ops-console");
  });

  it("the provider derives the style from the layout even when state is set directly", () => {
    useThemeStore.setState({ layoutId: "briefing", styleId: "ops-console" });
    const { container } = render(
      <AppThemeProvider>
        <LogoSlot />
      </AppThemeProvider>,
    );
    expect(container.querySelector("[data-theme]")?.getAttribute("data-ui-style")).toBe(
      "enterprise-fluent",
    );
  });
});
