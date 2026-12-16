import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { AppThemeProvider } from "./AppThemeProvider";
import { LogoSlot } from "./LogoSlot";
import { ThemeGallery } from "./ThemeGallery";
import { useUiLayout } from "./layouts";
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
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    // No explicit mode stored: the style's preferred mode applies.
    expect(useThemeStore.getState().themeName).toBe("dark");
  });

  it("never rewrites a stored record that has no styleId", () => {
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

  it("setStyle persists styleId only when the user picks a style", () => {
    act(() => {
      useThemeStore.getState().setTheme("light");
    });
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null")).toEqual({
      themeName: "light",
    });
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    expect(JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null")).toEqual({
      themeName: "light",
      styleId: "ops-console",
    });
    // The user chose a mode explicitly, so picking a style keeps it.
    expect(useThemeStore.getState().themeName).toBe("light");
    useThemeStore.getState().setStyle("nope" as never);
    expect(useThemeStore.getState().styleId).toBe("ops-console");
  });

  it("picking a style switches to its preferred mode only if the user never chose a mode", () => {
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    expect(useThemeStore.getState().themeName).toBe("dark");
    act(() => {
      useThemeStore.getState().setStyle("enterprise-fluent");
    });
    expect(useThemeStore.getState().themeName).toBe("light");
  });

  it("style precedence is user, then deployment default, then built-in", () => {
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console" });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    // Deployment style supplies the mode when nobody chose one.
    expect(useThemeStore.getState().themeName).toBe("dark");
    useThemeStore.getState().applyDeploymentDefault({ styleId: "bogus" });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    act(() => {
      useThemeStore.getState().setStyle("enterprise-fluent");
    });
    useThemeStore.getState().applyDeploymentDefault({ styleId: "ops-console" });
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
  });

  it("mode precedence is user, then deployment default, then the style preferred mode", () => {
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
      useThemeStore.getState().setStyle("ops-console");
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
  const ALL_READY = ["classic", "console", "briefing", "map"] as const;

  function stored(): unknown {
    return JSON.parse(window.localStorage.getItem(THEME_STORAGE_KEY) ?? "null");
  }

  function seed(record: Record<string, unknown>): void {
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify(record));
    reloadStoredTheme();
  }

  beforeEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().setSelectableLayouts(["classic"]);
    reloadStoredTheme();
  });

  afterEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().setSelectableLayouts(["classic"]);
    reloadStoredTheme();
  });

  it("with nothing stored and no ready layout, everything is as before PRP-142", () => {
    const state = useThemeStore.getState();
    expect(state.layoutId).toBe("classic");
    expect(state.styleId).toBe("enterprise-fluent");
    expect(state.themeName).toBe("light");
    expect(state.selectableLayoutIds).toEqual(["classic"]);
  });

  it("while only classic is ready, a stored layout or old style changes nothing", () => {
    seed({ layoutId: "console" });
    expect(useThemeStore.getState().layoutId).toBe("classic");
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    seed({ styleId: "ops-console" });
    // Today's styleId behaviour is untouched: the user's style and its preferred mode.
    expect(useThemeStore.getState().layoutId).toBe("classic");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    expect(useThemeStore.getState().themeName).toBe("dark");
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "briefing" });
    expect(useThemeStore.getState().layoutId).toBe("classic");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
  });

  it("setLayout ignores unknown and unready layouts and writes nothing for them", () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    useThemeStore.getState().setLayout("console");
    useThemeStore.getState().setLayout("bogus" as never);
    expect(setItem).not.toHaveBeenCalled();
    expect(useThemeStore.getState().layoutId).toBe("classic");
  });

  it("setLayout stores layoutId in the ns.theme record and applies the layout's style", () => {
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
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
    useThemeStore.setState({ layoutId: "classic" });
    reloadStoredTheme();
    expect(useThemeStore.getState().layoutId).toBe("map");
  });

  it("ignores an unknown stored layoutId and drops it on the next write", () => {
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
    seed({ layoutId: "dashboard", themeName: "dark" });
    expect(useThemeStore.getState().layoutId).toBe("classic");
    act(() => {
      useThemeStore.getState().setPack("sample-agency");
    });
    expect(stored()).toEqual({ themeName: "dark", packId: "sample-agency" });
  });

  it("never rewrites a stored record without layoutId until the user chooses one", () => {
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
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
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
    seed({ styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("console");
    seed({ styleId: "enterprise-fluent" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    // A stored layoutId wins over the old style.
    seed({ styleId: "ops-console", layoutId: "map" });
    expect(useThemeStore.getState().layoutId).toBe("map");
    // Picking a UI style later in the session does not switch the layout.
    seed({});
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    expect(useThemeStore.getState().layoutId).toBe("classic");
  });

  it("maps an old styleId only when that layout is selectable", () => {
    useThemeStore.getState().setSelectableLayouts(["classic", "briefing"]);
    seed({ styleId: "ops-console" });
    expect(useThemeStore.getState().layoutId).toBe("classic");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    act(() => {
      useThemeStore.getState().setSelectableLayouts(["classic", "briefing", "console"]);
    });
    expect(useThemeStore.getState().layoutId).toBe("console");
  });

  it("layout precedence is user, then old style, then deployment default, then built-in", () => {
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
    expect(useThemeStore.getState().layoutId).toBe("classic");
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "briefing" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    expect(useThemeStore.getState().themeName).toBe("light");
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "nope" });
    expect(useThemeStore.getState().layoutId).toBe("briefing");
    act(() => {
      useThemeStore.getState().setLayout("console");
    });
    useThemeStore.getState().applyDeploymentDefault({ layoutId: "map" });
    expect(useThemeStore.getState().layoutId).toBe("console");
  });

  it("classic keeps the user's style; any other layout overrides it", () => {
    useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    act(() => {
      useThemeStore.getState().setLayout("briefing");
    });
    expect(useThemeStore.getState().styleId).toBe("enterprise-fluent");
    act(() => {
      useThemeStore.getState().setLayout("classic");
    });
    expect(useThemeStore.getState().styleId).toBe("ops-console");
  });

  it("drops unknown ids from the selectable set and never empties it", () => {
    useThemeStore.getState().setSelectableLayouts(["bogus"]);
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(["classic"]);
    useThemeStore.getState().setSelectableLayouts(["classic", "console", "console", "x"]);
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(["classic", "console"]);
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
    expect(root()?.getAttribute("data-ui-layout")).toBe("classic");
    expect(screen.getByTestId("layout-probe").textContent).toBe("classic:enterprise-fluent");
    act(() => {
      useThemeStore.getState().setSelectableLayouts([...ALL_READY]);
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
