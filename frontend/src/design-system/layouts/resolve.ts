import type { UiStyleId } from "../styles";
import type { StyleColourMode } from "../tokens";
import { DEFAULT_LAYOUT_ID } from "./registry";
import type { LayoutId, UiLayout } from "./types";

/**
 * A `styleId` stored before PRP-142 maps once to a layout, only when no `layoutId` is stored and
 * the mapped layout is selectable (its module is ready).
 */
export const LEGACY_STYLE_LAYOUT: Readonly<Record<UiStyleId, LayoutId>> = {
  "ops-console": "console",
  "enterprise-fluent": "briefing",
};

export interface LayoutInputs {
  /** The user's stored `layoutId` (already validated as a known id), if any. */
  readonly stored?: LayoutId | undefined;
  /** The user's stored `styleId` from before PRP-142, if any. */
  readonly storedStyleId?: UiStyleId | undefined;
  /** The deployment default from `config.json` (`defaultLayout`), if any. */
  readonly deployment?: LayoutId | undefined;
  /** Layouts whose module is ready; `classic` is always among them while it exists. */
  readonly selectable: readonly LayoutId[];
}

/**
 * The effective layout. Precedence, each step only when the layout is selectable:
 * 1. the stored `layoutId` (a stored but unselectable id skips step 2: the user did choose);
 * 2. the stored legacy `styleId`, mapped by `LEGACY_STYLE_LAYOUT` (only with no `layoutId`);
 * 3. the deployment default;
 * 4. `DEFAULT_LAYOUT_ID`.
 * With no layout but `classic` selectable the result is always `classic`.
 */
export function resolveLayoutId(inputs: LayoutInputs): LayoutId {
  const selectable = (id: LayoutId | undefined): id is LayoutId =>
    id !== undefined && inputs.selectable.includes(id);
  if (inputs.stored !== undefined) {
    if (selectable(inputs.stored)) return inputs.stored;
  } else if (inputs.storedStyleId !== undefined) {
    const mapped = LEGACY_STYLE_LAYOUT[inputs.storedStyleId];
    if (selectable(mapped)) return mapped;
  }
  if (selectable(inputs.deployment)) return inputs.deployment;
  return DEFAULT_LAYOUT_ID;
}

/** The effective UI style: the layout's style, except `classic`, which keeps `classicStyleId`. */
export function layoutStyleId(layout: UiLayout, classicStyleId: UiStyleId): UiStyleId {
  return layout.id === "classic" ? classicStyleId : layout.styleId;
}

/**
 * The mode used when neither the user nor the deployment chose one: the layout's preferred mode,
 * except `classic`, which keeps the style's preferred mode.
 */
export function layoutPreferredMode(
  layout: UiLayout,
  classicPreferredMode: StyleColourMode,
): StyleColourMode {
  return layout.id === "classic" ? classicPreferredMode : layout.preferredMode;
}
