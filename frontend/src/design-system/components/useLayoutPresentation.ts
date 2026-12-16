import { useUiLayout } from "../layouts";
import { useUiStyle, type ComponentTreatment, type UiDensity } from "../styles";

/**
 * What the shared primitives read from the active layout (PRP-142 item 2). One hook, so the
 * "classic keeps today's look" rule lives in one place and no component compares layout ids.
 *
 * Under `classic` the layout carries no look of its own: density comes from the user's UI style
 * and the type stacks stay the theme's (`undefined`), so existing pages do not change by a pixel.
 * Under console, briefing and map the layout's own density and type stacks apply.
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
  // The one place a layout id is compared: classic defers to the user's UI style.
  const ownLook = layout.id !== "classic";
  return {
    density: ownLook ? layout.density : style.density,
    displayFamily: ownLook ? layout.typography.displayFamily : undefined,
    displayWeight: ownLook ? layout.typography.displayWeight : undefined,
    monoFamily: ownLook ? layout.typography.monoFamily : undefined,
    treatment: style.treatment,
  };
}
