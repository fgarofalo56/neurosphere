import { create } from "zustand";
import {
  LEGACY_STYLE_LAYOUT,
  UI_LAYOUT_IDS,
  DEFAULT_LAYOUT_ID,
  getUiLayout,
  isLayoutId,
  resolveLayoutId,
} from "./layouts";
import type { LayoutId } from "./layouts";
import { isUiStyleId } from "./styles";
import type { UiStyleId } from "./styles";
import { DEFAULT_THEME_PACK_ID, THEME_PACKS } from "./themes";
import { THEME_NAMES } from "./tokens";
import type { ThemeName } from "./tokens";

/** Single localStorage key holding `{ packId, themeName, styleId?, layoutId? }` as JSON. */
export const THEME_STORAGE_KEY = "ns.theme";

export interface ThemeState {
  themeName: ThemeName;
  packId: string;
  /** Effective UI style: always the one the effective layout inherits (derived, never chosen). */
  styleId: UiStyleId;
  /** Effective layout (PRP-142); see `layouts/README.md` for the precedence. */
  layoutId: LayoutId;
  /** Layouts whose module is ready, registered by the app (`setSelectableLayouts`). */
  selectableLayoutIds: readonly LayoutId[];
  setTheme: (name: ThemeName) => void;
  setPack: (packId: string) => void;
  /**
   * Choose a layout. Ignored unless the id is known and selectable. Stored as `layoutId`; the
   * mode follows the layout's preferredMode only if the user never explicitly chose a mode.
   */
  setLayout: (layoutId: LayoutId) => void;
  /**
   * Which layouts may be effective (their module is ready). Set by the app shell registry; not a
   * user preference and never stored. Unknown ids are dropped.
   */
  setSelectableLayouts: (ids: readonly string[]) => void;
  /**
   * Apply the deployment-level default (from runtime config). A value the user already chose
   * (kept in local storage) wins; unknown values are ignored. A deployment `styleId` maps to a
   * layout like an old stored one, unless the deployment also names a `layoutId`.
   */
  applyDeploymentDefault: (defaults: {
    packId?: string;
    themeName?: string;
    styleId?: string;
    layoutId?: string;
  }) => void;
}

export function isThemeName(value: unknown): value is ThemeName {
  return typeof value === "string" && (THEME_NAMES as readonly string[]).includes(value);
}

export function isThemePackId(value: unknown): value is string {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(THEME_PACKS, value);
}

interface StoredTheme {
  packId?: string;
  themeName?: ThemeName;
  styleId?: UiStyleId;
  layoutId?: LayoutId;
}

/**
 * `classic` was the single shell of the interim PRP-142 build; it no longer exists. A record that
 * still names it falls back to the default layout, and its `styleId` does not map to a layout.
 */
const RETIRED_LAYOUT_ID = "classic";

/** Reads and validates the stored preference; unknown values are dropped, errors swallowed. */
function readStored(): { stored: StoredTheme; retiredLayout: boolean } {
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === null) return { stored: {}, retiredLayout: false };
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return { stored: {}, retiredLayout: false };
    }
    const record = parsed as Record<string, unknown>;
    const out: StoredTheme = {};
    if (isThemePackId(record["packId"])) out.packId = record["packId"];
    if (isThemeName(record["themeName"])) out.themeName = record["themeName"];
    if (isUiStyleId(record["styleId"])) out.styleId = record["styleId"];
    if (isLayoutId(record["layoutId"])) out.layoutId = record["layoutId"];
    return { stored: out, retiredLayout: record["layoutId"] === RETIRED_LAYOUT_ID };
  } catch {
    return { stored: {}, retiredLayout: false };
  }
}

function writeStored(value: StoredTheme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify(value));
  } catch {
    // Storage may be unavailable or full; the preference then lasts for this session only.
  }
}

/** What the user has explicitly chosen (loaded from storage, extended by the setters). */
let chosen: StoredTheme = {};

/**
 * The `styleId` that was stored when the record was read. Only this one maps to a layout (once,
 * at load), so it never switches the layout later in the same session. Undefined when the record
 * named the removed `classic` layout: that user falls back to the default.
 */
let legacyStyleId: UiStyleId | undefined;

function loadStored(): void {
  const { stored, retiredLayout } = readStored();
  chosen = stored;
  legacyStyleId = retiredLayout ? undefined : stored.styleId;
}
loadStored();

/** Deployment defaults applied this session (never written to storage). */
let deployment: {
  packId?: string;
  themeName?: ThemeName;
  styleId?: UiStyleId;
  layoutId?: LayoutId;
} = {};

/**
 * Layouts whose module is ready. Seeded with every layout so the first render is already the
 * resolved layout (no frame shows a shell the registry would not offer); the app narrows it with
 * `setSelectableLayouts` from the registry.
 */
let selectable: readonly LayoutId[] = UI_LAYOUT_IDS;

/** The deployment's layout: `defaultLayout`, else the layout an old `defaultStyle` maps to. */
function deploymentLayout(): LayoutId | undefined {
  if (deployment.layoutId !== undefined) return deployment.layoutId;
  return deployment.styleId === undefined ? undefined : LEGACY_STYLE_LAYOUT[deployment.styleId];
}

function effectiveLayout(): LayoutId {
  return resolveLayoutId({
    stored: chosen.layoutId,
    storedStyleId: legacyStyleId,
    deployment: deploymentLayout(),
    selectable,
  });
}

function effectiveStyle(): UiStyleId {
  return getUiLayout(effectiveLayout()).styleId;
}

function effectiveMode(): ThemeName {
  return chosen.themeName ?? deployment.themeName ?? getUiLayout(effectiveLayout()).preferredMode;
}

function derived(): Pick<ThemeState, "layoutId" | "styleId" | "themeName"> {
  return { layoutId: effectiveLayout(), styleId: effectiveStyle(), themeName: effectiveMode() };
}

/**
 * Re-read local storage (tests, or a storage event). Resets the store to the stored preference
 * or the built-in defaults. The selectable layouts are app configuration and are kept.
 */
export function reloadStoredTheme(): void {
  loadStored();
  deployment = {};
  useThemeStore.setState({
    packId: chosen.packId ?? DEFAULT_THEME_PACK_ID,
    selectableLayoutIds: selectable,
    ...derived(),
  });
}

function sameIds(a: readonly LayoutId[], b: readonly LayoutId[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i]);
}

/**
 * UI-only presentation state. Switching is an in-memory update plus a best-effort write to local
 * storage: no navigation, no network. It never feeds an access decision.
 */
export const useThemeStore = create<ThemeState>()((set) => ({
  themeName: effectiveMode(),
  packId: chosen.packId ?? DEFAULT_THEME_PACK_ID,
  styleId: effectiveStyle(),
  layoutId: effectiveLayout(),
  selectableLayoutIds: selectable,
  setTheme: (name) => {
    chosen = { ...chosen, themeName: name };
    writeStored(chosen);
    set({ themeName: name });
  },
  setPack: (packId) => {
    if (!isThemePackId(packId)) return;
    chosen = { ...chosen, packId };
    writeStored(chosen);
    set({ packId });
  },
  setLayout: (layoutId) => {
    if (!isLayoutId(layoutId) || !selectable.includes(layoutId)) return;
    chosen = { ...chosen, layoutId };
    writeStored(chosen);
    set(derived());
  },
  setSelectableLayouts: (ids) => {
    const known = ids.filter(isLayoutId);
    const next = known.length === 0 ? [DEFAULT_LAYOUT_ID] : Array.from(new Set(known));
    if (sameIds(next, selectable)) return;
    selectable = next;
    set({ selectableLayoutIds: selectable, ...derived() });
  },
  applyDeploymentDefault: (defaults) => {
    if (isThemePackId(defaults.packId)) deployment.packId = defaults.packId;
    if (isThemeName(defaults.themeName)) deployment.themeName = defaults.themeName;
    if (isUiStyleId(defaults.styleId)) deployment.styleId = defaults.styleId;
    if (isLayoutId(defaults.layoutId)) deployment.layoutId = defaults.layoutId;
    const next: Partial<Pick<ThemeState, "packId" | "themeName" | "styleId" | "layoutId">> = {};
    if (chosen.packId === undefined && deployment.packId !== undefined) {
      next.packId = deployment.packId;
    }
    // Only recompute what this call can affect, so unrelated direct state is left alone.
    const layoutGiven = isLayoutId(defaults.layoutId);
    const styleGiven = isUiStyleId(defaults.styleId);
    // A deployment `styleId` can change the layout it maps to, so it recomputes the layout too.
    if (layoutGiven || styleGiven) next.layoutId = effectiveLayout();
    if (layoutGiven || styleGiven) next.styleId = effectiveStyle();
    if (layoutGiven || styleGiven || isThemeName(defaults.themeName)) {
      next.themeName = effectiveMode();
    }
    if (Object.keys(next).length > 0) set(next);
  },
}));
