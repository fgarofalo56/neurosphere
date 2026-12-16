import { Suspense, type ReactElement } from "react";
import { getLayoutModule } from "../../../app/layouts/registry";
import { useUiLayout } from "../../../design-system";

/**
 * The index route `/` (PRP-142): renders the active layout's `Home`. This folder is the only place
 * under `features/` allowed to read the layout (`tests/static/no-layout-branching.test.ts`).
 */
export function HomeSwitch(): ReactElement {
  const layout = useUiLayout();
  const { Home } = getLayoutModule(layout.id);
  return (
    // The Map home is loaded lazily; the Console and Briefing homes never suspend.
    <Suspense fallback={null}>
      <Home />
    </Suspense>
  );
}
