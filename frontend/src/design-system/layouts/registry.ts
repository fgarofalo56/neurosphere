import type { LayoutId, UiLayout, UiLayoutTypography } from "./types";

/**
 * Built-in default layout. Stays `classic` until PRP-142 item 12 flips it to `briefing`
 * (clarification 3 and 5), so nothing changes for any user while the layouts are built.
 */
export const DEFAULT_LAYOUT_ID: LayoutId = "classic";

export const UI_LAYOUT_IDS: readonly LayoutId[] = ["classic", "console", "briefing", "map"];

/** System sans stack (no web fonts). */
const SANS =
  '"Segoe UI Variable", "Segoe UI", system-ui, -apple-system, "Helvetica Neue", sans-serif';
/** System serif stack for Briefing display headings. */
const SERIF =
  'Charter, "Bitstream Charter", "Sitka Text", Cambria, Georgia, "Times New Roman", serif';
const MONO = '"Cascadia Mono", Consolas, "SFMono-Regular", Menlo, "Liberation Mono", monospace';

const SANS_TYPE: UiLayoutTypography = {
  bodyFamily: SANS,
  displayFamily: SANS,
  monoFamily: MONO,
  displayWeight: 600,
};

export const classicLayout: UiLayout = {
  id: "classic",
  displayName: "Classic",
  // Ignored: classic keeps the user's own UI style choice (see the store precedence).
  styleId: "enterprise-fluent",
  preferredMode: "light",
  density: "comfortable",
  navigation: "drawer",
  typography: SANS_TYPE,
};

export const consoleLayout: UiLayout = {
  id: "console",
  displayName: "Console",
  styleId: "ops-console",
  preferredMode: "dark",
  density: "compact",
  navigation: "rail",
  typography: SANS_TYPE,
};

export const briefingLayout: UiLayout = {
  id: "briefing",
  displayName: "Briefing",
  styleId: "enterprise-fluent",
  preferredMode: "light",
  density: "comfortable",
  navigation: "topbar",
  typography: { bodyFamily: SANS, displayFamily: SERIF, monoFamily: MONO, displayWeight: 600 },
};

/** Map inherits enterprise-fluent surfaces with compact rails; colour is the theme pack's brand ramp. */
export const mapLayout: UiLayout = {
  id: "map",
  displayName: "Map",
  styleId: "enterprise-fluent",
  preferredMode: "dark",
  density: "compact",
  navigation: "tasks",
  typography: SANS_TYPE,
};

export const UI_LAYOUTS: Readonly<Record<LayoutId, UiLayout>> = {
  classic: classicLayout,
  console: consoleLayout,
  briefing: briefingLayout,
  map: mapLayout,
};

export function isLayoutId(value: unknown): value is LayoutId {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(UI_LAYOUTS, value);
}

/** Unknown or missing ids fall back to the built-in default layout. */
export function getUiLayout(id: string | null | undefined): UiLayout {
  return isLayoutId(id) ? UI_LAYOUTS[id] : UI_LAYOUTS[DEFAULT_LAYOUT_ID];
}
