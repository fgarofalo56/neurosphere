import { Suspense, type ReactElement } from "react";
import { getLayoutModule } from "../../../app/layouts/registry";
import { useUiLayout } from "../../../design-system";

/**
 * The index route `/` (PRP-142): renders the active layout's `Home`. `classic` renders today's
 * `OverviewPage` untouched. This folder is the only place under `features/` allowed to read the
 * layout (`tests/static/no-layout-branching.test.ts`).
 */
export function HomeSwitch(): ReactElement {
  const layout = useUiLayout();
  const { Home } = getLayoutModule(layout.id);
  return (
    // The Map home is loaded lazily; the classic home never suspends.
    <Suspense fallback={null}>
      <Home />
    </Suspense>
  );
}
