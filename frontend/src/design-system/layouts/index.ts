export { UiLayoutContext, useUiLayout } from "./context";
export {
  DEFAULT_LAYOUT_ID,
  UI_LAYOUTS,
  UI_LAYOUT_IDS,
  briefingLayout,
  consoleLayout,
  getUiLayout,
  isLayoutId,
  mapLayout,
} from "./registry";
export { LEGACY_STYLE_LAYOUT, resolveLayoutId } from "./resolve";
export type { LayoutInputs } from "./resolve";
export type { LayoutId, LayoutNavigation, UiLayout, UiLayoutTypography } from "./types";
