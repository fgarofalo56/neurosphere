import { Suspense, useEffect, useRef, type ReactElement } from "react";
import { useUiLayout } from "../design-system";
import { getLayoutModule } from "./layouts/registry";
import { focusMain } from "./layouts/shared/SkipLink";
import { useShellModel } from "./layouts/shared/useShellModel";
import type { NavItem } from "./navigation";

export { MAIN_ID, PRODUCT_NAME } from "./layouts/shared/constants";

export interface ShellProps {
  readonly staticItems: readonly NavItem[];
  readonly useNavItems: (() => readonly NavItem[]) | undefined;
}

/** Attempts to focus `main` after a layout switch (a lazily loaded shell may need a moment). */
const FOCUS_ATTEMPTS = 20;
const FOCUS_RETRY_MS = 50;

/**
 * Moves focus to the main landmark when the layout changes (not on the first render). The page
 * under `<Outlet />` remounts in the new shell; the route, query string and domain are kept
 * because the router lives outside the shell.
 */
function useFocusMainOnLayoutChange(layoutId: string): void {
  const previous = useRef(layoutId);
  useEffect(() => {
    if (previous.current === layoutId) return undefined;
    previous.current = layoutId;
    let attempts = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const attempt = (): void => {
      attempts += 1;
      // Focus only: the new shell starts at the top of the page, with its header in view.
      if (focusMain({ scroll: false })) {
        document.documentElement.scrollTop = 0;
        return;
      }
      if (attempts >= FOCUS_ATTEMPTS) return;
      timer = setTimeout(attempt, FOCUS_RETRY_MS);
    };
    attempt();
    return () => {
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [layoutId]);
}

/**
 * The app shell every route renders inside. It computes the ONE navigation model
 * (`useShellModel`) and renders the active layout's `Shell` with it (PRP-142); the layout draws the
 * skip link, header, navigation, `main` and the one CopilotDock (`layouts/contract.ts`).
 */
export function Shell({ staticItems, useNavItems }: ShellProps): ReactElement {
  const items = useNavItems === undefined ? staticItems : useNavItems();
  const model = useShellModel(items);
  const layout = useUiLayout();
  const { Shell: LayoutShell } = getLayoutModule(layout.id);
  useFocusMainOnLayoutChange(layout.id);
  // The deployment default theme and layout are applied in Providers, before the shell.

  // The browser's default 8px body margin would inset the shell; there is no global stylesheet.
  useEffect(() => {
    const previous = document.body.style.margin;
    document.body.style.margin = "0";
    return () => {
      document.body.style.margin = previous;
    };
  }, []);

  return (
    // A lazily loaded layout (Map) suspends here; Console and Briefing never do.
    <Suspense fallback={null}>
      <LayoutShell model={model} />
    </Suspense>
  );
}
