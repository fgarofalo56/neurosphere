import { useUiLayout } from "../layouts";
import { useUiStyle, type ComponentTreatment, type UiDensity } from "../styles";

/**
 * What the shared primitives read from the active layout (PRP-142 item 2). One hook, so no
 * component compares layout ids: density and type stacks come from the layout, the header and
 * stripe treatment from the UI style the layout inherits.
 */
export interface LayoutPresentation {
  readonly density: UiDensity;
  /** Display heading stack (a serif in Briefing); `undefined` keeps the theme's font. */
  readonly displayFamily: string | undefined;
  readonly displayWeight: number | undefined;
  /** Monospace stack for ids and figures; `undefined` keeps the theme's monospace token. */
  readonly monoFamily: string | undefined;
  readonly treatment: ComponentTreatment;
}

export function useLayoutPresentation(): LayoutPresentation {
  const layout = useUiLayout();
  const style = useUiStyle();
  return {
    density: layout.density,
    displayFamily: layout.typography.displayFamily,
    displayWeight: layout.typography.displayWeight,
    monoFamily: layout.typography.monoFamily,
    treatment: style.treatment,
  };
}
