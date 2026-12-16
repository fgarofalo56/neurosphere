import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { AppThemeProvider } from "../AppThemeProvider";
import type { LayoutId } from "../layouts";
import { reloadStoredTheme, useThemeStore } from "../theme-store";
import type { ThemeName } from "../tokens";

/** Layout ids a test can render, in registry order. */
export const TEST_LAYOUTS: readonly LayoutId[] = ["classic", "console", "briefing", "map"];
/** The three PRP-142 layouts. */
export const NEW_LAYOUTS: readonly LayoutId[] = ["console", "briefing", "map"];
export const TEST_MODES: readonly ThemeName[] = ["light", "dark", "high-contrast"];

/** Clears the stored theme record and returns the store to classic. Call from afterEach. */
export function resetLayoutStore(): void {
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(["classic"]);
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
