import { describe, expect, it } from "vitest";
import { UI_STYLES } from "../styles";
import {
  DEFAULT_LAYOUT_ID,
  LEGACY_STYLE_LAYOUT,
  UI_LAYOUTS,
  UI_LAYOUT_IDS,
  getUiLayout,
  isLayoutId,
  resolveLayoutId,
} from "./index";
import type { LayoutId, UiLayout } from "./index";

const ALL: readonly LayoutId[] = ["console", "briefing", "map"];

describe("layout registry", () => {
  it("registers exactly the three ids with the owner's labels", () => {
    expect([...UI_LAYOUT_IDS]).toEqual(ALL);
    expect(Object.keys(UI_LAYOUTS).sort()).toEqual([...ALL].sort());
    expect(UI_LAYOUTS.console.displayName).toBe("Console");
    expect(UI_LAYOUTS.briefing.displayName).toBe("Briefing");
    expect(UI_LAYOUTS.map.displayName).toBe("Map");
    for (const id of ALL) expect(UI_LAYOUTS[id].id).toBe(id);
  });

  it("has no classic layout and makes Briefing the built-in default (clarification 3)", () => {
    expect(DEFAULT_LAYOUT_ID).toBe("briefing");
    expect(isLayoutId("classic")).toBe(false);
    expect(getUiLayout("classic").id).toBe("briefing");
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
      preferredMode: "dark",
      density: "compact",
      navigation: "tasks",
    });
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
    for (const bad of [
      "",
      "Console",
      "classic",
      "dashboard",
      "__proto__",
      "toString",
      1,
      null,
      undefined,
    ]) {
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
    expect(resolveLayoutId({ deployment: "console", selectable: ALL })).toBe("console");
    expect(resolveLayoutId({ selectable: ALL })).toBe(DEFAULT_LAYOUT_ID);
    expect(resolveLayoutId({ selectable: ALL })).toBe("briefing");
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
    expect(resolveLayoutId({ storedStyleId: "ops-console", selectable: ["briefing", "map"] })).toBe(
      "briefing",
    );
    expect(
      resolveLayoutId({
        storedStyleId: "ops-console",
        deployment: "map",
        selectable: ["briefing", "map"],
      }),
    ).toBe("map");
  });

  it("never maps a legacy styleId when a layoutId is stored, even an unselectable one", () => {
    expect(
      resolveLayoutId({
        stored: "map",
        storedStyleId: "ops-console",
        selectable: ["briefing", "console"],
      }),
    ).toBe("briefing");
  });

  it("ignores a deployment default that is not selectable", () => {
    expect(resolveLayoutId({ deployment: "map", selectable: ["briefing", "console"] })).toBe(
      "briefing",
    );
  });
});
