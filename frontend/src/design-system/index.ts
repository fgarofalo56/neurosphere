export { AppThemeProvider } from "./AppThemeProvider";
export type { AppThemeProviderProps } from "./AppThemeProvider";
export { LogoSlot } from "./LogoSlot";
export type { LogoSlotProps } from "./LogoSlot";
export { ThemeGallery } from "./ThemeGallery";
export { PageHeader, PageTemplate, PageToolbar, countKpis, kpiColumns } from "./page";
export type { PageHeaderProps, PageTemplateProps, PageToolbarProps } from "./page";
export { NODE_TYPES, NodeTypeIcon, nodeTypeLabel, nodeTypeShape } from "./icons";
export type { NodeShape, NodeType, NodeTypeIconProps } from "./icons";
export * from "./components";
export * from "./charts";
export * from "./brand";
export * from "./format";
export {
  DEFAULT_UI_STYLE_ID,
  UI_STYLES,
  UI_STYLE_IDS,
  getUiStyle,
  isUiStyleId,
  resolveStyledTheme,
  resolveUiStyle,
  useUiStyle,
  UiStyleContext,
} from "./styles";
export type {
  ChartSeriesTheme,
  ChartTheme,
  ComponentTreatment,
  HealthColour,
  HealthPalette,
  HealthState,
  StyleOverrides,
  UiDensity,
  UiStyle,
  UiStyleId,
  UiStyleState,
} from "./styles";
export {
  DEFAULT_LAYOUT_ID,
  LEGACY_STYLE_LAYOUT,
  UI_LAYOUTS,
  UI_LAYOUT_IDS,
  UiLayoutContext,
  getUiLayout,
  isLayoutId,
  layoutPreferredMode,
  layoutStyleId,
  resolveLayoutId,
  useUiLayout,
} from "./layouts";
export type {
  LayoutId,
  LayoutInputs,
  LayoutNavigation,
  UiLayout,
  UiLayoutTypography,
} from "./layouts";
// PRP-142 item 2 primitives: placeholder modules created by item 1 and re-exported once here, so
// item 2 fills them without editing this barrel.
export { EntityName } from "./components/EntityName";
export type { EntityNameProps } from "./components/EntityName";
export { HelpPopover } from "./components/HelpPopover";
export type { HelpPopoverProps } from "./components/HelpPopover";
export { humanizeId } from "./components/humanizeId";
export { KPI_TILE_STATES } from "./components/KpiTile";
export type { KpiTileState } from "./components/KpiTile";
export { PAGE_SUMMARY_MAX_CHARS, isPageSummary } from "./page/summary";
export { NAV_ICON_NAMES, NavIcon } from "./icons/nav-icons";
export type { NavIconName, NavIconProps } from "./icons/nav-icons";
export { useThemeStore } from "./theme-store";
export type { ThemeState } from "./theme-store";
export {
  THEME_NAMES,
  darkTheme,
  highContrastPalette,
  highContrastTheme,
  lightTheme,
  neutralBrandRamp,
  themesByName,
  typographyScale,
} from "./tokens";
export type { ThemeName, TypeScaleName, TypeStyle } from "./tokens";
export { THEME_STORAGE_KEY, isThemeName, isThemePackId, reloadStoredTheme } from "./theme-store";
export {
  DEFAULT_THEME_PACK_ID,
  LOGO_SLOT_NAMES,
  THEME_PACKS,
  defaultPack,
  getThemePack,
  resolveTheme,
  sampleAgencyPack,
} from "./themes";
export type { LogoAsset, LogoSlotName, LogoSlotSpec, LogoSlots, ThemePack } from "./themes";
