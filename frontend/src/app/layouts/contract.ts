import type { ComponentType } from "react";
import type { DerivedAccess } from "../derivedAccess";
import type { NavGroup, NavItem, NavSection } from "../navigation";

/**
 * PRP-142 shell contract (frozen by item 1; later changes are additive only).
 *
 * `Shell.tsx` computes ONE `ShellModel` per render with `useShellModel()` and hands it to the
 * active layout's `Shell`. A layout presents the model; it never filters entries itself, so an
 * entry hidden by `isNavItemVisible` in one layout is hidden in all of them.
 */
export interface ShellModel {
  /** Navigation entries the caller may see (`isNavItemVisible`), in declaration order. */
  readonly items: readonly NavItem[];
  /** `items` grouped by `groupNavItems`: ungrouped first, then the nine groups in order. */
  readonly sections: readonly NavSection[];
  /** The entry matching the current path (`selectedNavTo`, no query string), if any. */
  readonly selectedTo: string | undefined;
  /** The group holding `selectedTo` (`groupOfPath`), if any. */
  readonly currentGroup: NavGroup | undefined;
  /** What the server derived for this token (`GET /api/v1/me/access`). */
  readonly access: DerivedAccess;
  /** Union of domain permissions and derived permissions the visibility check used. */
  readonly permissions: ReadonlySet<string>;
  /** The selected domain id ("" until known); navigation links carry it as `?domain_id=`. */
  readonly domainId: string;
  /** True on narrow viewports (max-width 720px), where navigation becomes an overlay. */
  readonly compact: boolean;
}

export interface LayoutShellProps {
  readonly model: ShellModel;
}

/**
 * One layout. `Shell` must render the shared `SkipLink`, exactly one `<main id="main-content">`
 * (tabIndex -1) around `<Outlet />` inside an `ErrorBoundary`, one navigation landmark named
 * "Primary", `SandboxBanner`, `DomainSwitcher` and `UserMenu` (through `HeaderControls`), and the
 * one `CopilotDock`. `Home` renders on the index route `/` through `HomeSwitch`.
 * `ready: false` keeps the layout out of the account menu and out of the store's selectable set.
 */
export interface LayoutModule {
  readonly Shell: ComponentType<LayoutShellProps>;
  readonly Home: ComponentType;
  readonly ready: boolean;
}
