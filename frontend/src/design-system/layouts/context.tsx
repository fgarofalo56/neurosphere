import { createContext, useContext } from "react";
import { DEFAULT_LAYOUT_ID, getUiLayout } from "./registry";
import type { UiLayout } from "./types";

/** Provided by AppThemeProvider. Outside a provider the built-in default layout applies. */
export const UiLayoutContext = createContext<UiLayout>(getUiLayout(DEFAULT_LAYOUT_ID));

/**
 * The active layout's presentation data. Only the app shell (`app/layouts/**`) and the homes
 * (`features/overview/homes/**`) may read it; pages never branch on the layout
 * (`tests/static/no-layout-branching.test.ts`).
 */
export function useUiLayout(): UiLayout {
  return useContext(UiLayoutContext);
}
