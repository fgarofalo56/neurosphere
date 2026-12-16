import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { AppThemeProvider } from "../AppThemeProvider";
import type { LayoutId } from "../layouts";
import { UI_LAYOUT_IDS } from "../layouts";
import { reloadStoredTheme, useThemeStore } from "../theme-store";
import type { ThemeName } from "../tokens";

/** Layout ids a test can render, in registry order. */
export const TEST_LAYOUTS: readonly LayoutId[] = UI_LAYOUT_IDS;
/** The three layouts (kept as a second name for the specs written when `classic` still existed). */
export const NEW_LAYOUTS: readonly LayoutId[] = UI_LAYOUT_IDS;
export const TEST_MODES: readonly ThemeName[] = ["light", "dark", "high-contrast"];

/** Clears the stored theme record and returns the store to the built-in default. Call from afterEach. */
export function resetLayoutStore(): void {
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(UI_LAYOUT_IDS);
  reloadStoredTheme();
}

/** Renders `ui` inside the theme provider with `layoutId` and `mode` active, in a router. */
export function renderInLayout(
  layoutId: LayoutId,
  mode: ThemeName,
  ui: ReactElement,
): ReturnType<typeof render> {
  const store = useThemeStore.getState();
  store.setSelectableLayouts(TEST_LAYOUTS);
  store.setLayout(layoutId);
  store.setTheme(mode);
  return render(
    <AppThemeProvider>
      <MemoryRouter>{ui}</MemoryRouter>
    </AppThemeProvider>,
  );
}
