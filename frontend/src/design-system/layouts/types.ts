import type { UiDensity, UiStyleId } from "../styles";
import type { StyleColourMode } from "../tokens";

/**
 * A layout is presentation DATA only (PRP-142): which UI style it inherits, its preferred colour
 * mode, density, how its navigation is drawn and its type stacks. It never carries roles,
 * permissions, routes or API behaviour; no-api-import.test.ts enforces that.
 *
 * `classic` is today's shell. It stays the default until PRP-142 item 12, which removes it.
 */
export type LayoutId = "classic" | "console" | "briefing" | "map";

/** How a layout presents the one navigation model (`groupNavItems`, `isNavItemVisible`). */
export type LayoutNavigation = "rail" | "topbar" | "tasks" | "drawer";

/** System font stacks only (no web fonts, clarification 12). */
export interface UiLayoutTypography {
  /** Body and control text. */
  readonly bodyFamily: string;
  /** Page titles and display headings (a serif stack in Briefing). */
  readonly displayFamily: string;
  /** Ids, figures and code. */
  readonly monoFamily: string;
  /** Weight of display headings. */
  readonly displayWeight: number;
}

export interface UiLayout {
  readonly id: LayoutId;
  /** Label shown in the account menu's "Layout" group. */
  readonly displayName: string;
  /**
   * The UI style the layout inherits (clarification 1). Ignored for `classic`, which keeps the
   * user's own style choice.
   */
  readonly styleId: UiStyleId;
  /** Mode applied when neither the user nor the deployment chose one (ignored for `classic`). */
  readonly preferredMode: StyleColourMode;
  readonly density: UiDensity;
  readonly navigation: LayoutNavigation;
  readonly typography: UiLayoutTypography;
}
