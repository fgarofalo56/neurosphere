import { describe, expect, it } from "vitest";
import { UI_STYLES } from "../styles";
import {
  DEFAULT_LAYOUT_ID,
  LEGACY_STYLE_LAYOUT,
  UI_LAYOUTS,
  UI_LAYOUT_IDS,
  getUiLayout,
  isLayoutId,
  layoutPreferredMode,
  layoutStyleId,
  resolveLayoutId,
} from "./index";
import type { LayoutId, UiLayout } from "./index";

const ALL: readonly LayoutId[] = ["classic", "console", "briefing", "map"];

describe("layout registry", () => {
  it("registers exactly the four ids with the owner's labels", () => {
    expect([...UI_LAYOUT_IDS]).toEqual(ALL);
    expect(Object.keys(UI_LAYOUTS).sort()).toEqual([...ALL].sort());
    expect(UI_LAYOUTS.console.displayName).toBe("Console");
    expect(UI_LAYOUTS.briefing.displayName).toBe("Briefing");
    expect(UI_LAYOUTS.map.displayName).toBe("Map");
    for (const id of ALL) expect(UI_LAYOUTS[id].id).toBe(id);
  });

  it("keeps classic as the built-in default until item 12", () => {
    expect(DEFAULT_LAYOUT_ID).toBe("classic");
  });

  it("names the inherited style and navigation of each layout (clarification 1)", () => {
    expect(UI_LAYOUTS.console).toMatchObject({
      styleId: "ops-console",
      preferredMode: "dark",
      density: "compact",
      navigation: "rail",
    });
    expect(UI_LAYOUTS.briefing).toMatchObject({
      styleId: "enterprise-fluent",
      preferredMode: "light",
      density: "comfortable",
      navigation: "topbar",
    });
    expect(UI_LAYOUTS.map).toMatchObject({
      styleId: "enterprise-fluent",
      density: "compact",
      navigation: "tasks",
    });
    expect(UI_LAYOUTS.classic.navigation).toBe("drawer");
    for (const id of ALL) expect(UI_STYLES[UI_LAYOUTS[id].styleId]).toBeDefined();
  });

  it("uses system font stacks only, with a serif display stack for Briefing", () => {
    for (const id of ALL) {
      const t = UI_LAYOUTS[id].typography;
      for (const family of [t.bodyFamily, t.displayFamily, t.monoFamily]) {
        expect(family).toMatch(/(sans-serif|serif|monospace)$/);
        expect(family).not.toMatch(/url\(|@font-face|googleapis/i);
      }
    }
    expect(UI_LAYOUTS.briefing.typography.displayFamily).toMatch(/serif$/);
    expect(UI_LAYOUTS.briefing.typography.displayFamily).not.toMatch(/sans-serif$/);
    expect(UI_LAYOUTS.console.typography.displayFamily).toMatch(/sans-serif$/);
  });

  it("validates ids and falls back to the default for unknown ones", () => {
    for (const id of ALL) expect(isLayoutId(id)).toBe(true);
    for (const bad of ["", "Console", "dashboard", "__proto__", "toString", 1, null, undefined]) {
      expect(isLayoutId(bad)).toBe(false);
    }
    expect(getUiLayout("nope").id).toBe(DEFAULT_LAYOUT_ID);
    expect(getUiLayout(undefined).id).toBe(DEFAULT_LAYOUT_ID);
    expect(getUiLayout("map").id).toBe("map");
  });

  it("has no permission, role or route related field", () => {
    // Compile-time exhaustive: adding a field to UiLayout fails typecheck here until reviewed.
    const FIELDS: Record<keyof UiLayout, true> = {
      id: true,
      displayName: true,
      styleId: true,
      preferredMode: true,
      density: true,
      navigation: true,
      typography: true,
    };
    const names = [...Object.keys(FIELDS), ...Object.keys(UI_LAYOUTS.console)];
    expect(names.filter((n) => /perm|role|route|scope|authz|auth|access|api/i.test(n))).toEqual([]);
  });
});

describe("layout resolution precedence", () => {
  const onlyClassic: readonly LayoutId[] = ["classic"];

  it("with no layout but classic selectable, every input resolves to classic", () => {
    const inputs = [
      {},
      { stored: "console" as const },
      { stored: "map" as const },
      { storedStyleId: "ops-console" as const },
      { storedStyleId: "enterprise-fluent" as const },
      { deployment: "briefing" as const },
      {
        stored: "briefing" as const,
        storedStyleId: "ops-console" as const,
        deployment: "map" as const,
      },
    ];
    for (const input of inputs) {
      expect(resolveLayoutId({ ...input, selectable: onlyClassic })).toBe("classic");
    }
  });

  it("is stored layoutId, then the legacy styleId mapping, then deployment, then default", () => {
    expect(
      resolveLayoutId({
        stored: "map",
        storedStyleId: "ops-console",
        deployment: "briefing",
        selectable: ALL,
      }),
    ).toBe("map");
    expect(
      resolveLayoutId({ storedStyleId: "ops-console", deployment: "briefing", selectable: ALL }),
    ).toBe("console");
    expect(resolveLayoutId({ deployment: "briefing", selectable: ALL })).toBe("briefing");
    expect(resolveLayoutId({ selectable: ALL })).toBe(DEFAULT_LAYOUT_ID);
  });

  it("maps the old styles once: ops-console to Console, enterprise-fluent to Briefing", () => {
    expect(LEGACY_STYLE_LAYOUT).toEqual({
      "ops-console": "console",
      "enterprise-fluent": "briefing",
    });
    expect(resolveLayoutId({ storedStyleId: "enterprise-fluent", selectable: ALL })).toBe(
      "briefing",
    );
  });

  it("maps a legacy styleId only when that layout is selectable", () => {
    expect(
      resolveLayoutId({ storedStyleId: "ops-console", selectable: ["classic", "briefing"] }),
    ).toBe("classic");
    expect(
      resolveLayoutId({
        storedStyleId: "ops-console",
        deployment: "briefing",
        selectable: ["classic", "briefing"],
      }),
    ).toBe("briefing");
  });

  it("never maps a legacy styleId when a layoutId is stored, even an unselectable one", () => {
    expect(
      resolveLayoutId({
        stored: "map",
        storedStyleId: "ops-console",
        selectable: ["classic", "console"],
      }),
    ).toBe("classic");
  });

  it("ignores a deployment default that is not selectable", () => {
    expect(resolveLayoutId({ deployment: "map", selectable: ["classic", "console"] })).toBe(
      "classic",
    );
  });
});

describe("effective style and mode of a layout", () => {
  it("is the layout's style, except classic, which keeps the user's style", () => {
    expect(layoutStyleId(UI_LAYOUTS.classic, "ops-console")).toBe("ops-console");
    expect(layoutStyleId(UI_LAYOUTS.classic, "enterprise-fluent")).toBe("enterprise-fluent");
    expect(layoutStyleId(UI_LAYOUTS.console, "enterprise-fluent")).toBe("ops-console");
    expect(layoutStyleId(UI_LAYOUTS.briefing, "ops-console")).toBe("enterprise-fluent");
    expect(layoutStyleId(UI_LAYOUTS.map, "ops-console")).toBe("enterprise-fluent");
  });

  it("prefers the layout's mode, except classic, which keeps the style's", () => {
    expect(layoutPreferredMode(UI_LAYOUTS.classic, "dark")).toBe("dark");
    expect(layoutPreferredMode(UI_LAYOUTS.classic, "light")).toBe("light");
    expect(layoutPreferredMode(UI_LAYOUTS.console, "light")).toBe("dark");
    expect(layoutPreferredMode(UI_LAYOUTS.briefing, "dark")).toBe("light");
    expect(layoutPreferredMode(UI_LAYOUTS.map, "light")).toBe("dark");
  });
});
