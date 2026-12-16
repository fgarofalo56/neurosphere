import { Suspense, type ReactElement } from "react";
import { Outlet, type RouteObject } from "react-router";
import { vi } from "vitest";
import type { DomainEntry } from "../../domain";
import type { NavItem } from "../../navigation";
import { HarnessLocation, harnessDomain } from "../layout-test-harness";
import { useShellModel } from "../shared/useShellModel";
import { BriefingShell } from "./BriefingShell";

/** Shared setup for the Briefing shell tests (not a test file). */

export const BRIEFING_NAV: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/map", label: "Map", group: "Agents", permission: "data.read" },
  { to: "/catalog", label: "Catalog", group: "Agents", permission: "data.read" },
  { to: "/page", label: "Some page", group: "Quality" },
  {
    to: "/admin/sources/connectors",
    label: "Admin: Connectors",
    group: "Admin",
    permission: "config.manage",
  },
  { to: "/admin/secret", label: "Admin: Secret", group: "Admin", permission: "never.granted" },
];

/** A domain whose caller holds the permission the Sources entry needs. */
export function adminDomain(): DomainEntry {
  return { ...harnessDomain("d:1", "One"), permissions: ["data.read", "config.manage"] };
}

export function viewerDomain(): DomainEntry {
  return harnessDomain("d:1", "One");
}

/** The Briefing shell rendered directly with the real shell model over `BRIEFING_NAV`. */
export function briefingTree(): RouteObject[] {
  function Host(): ReactElement {
    const model = useShellModel(BRIEFING_NAV);
    return (
      <Suspense fallback={null}>
        <BriefingShell model={model} />
      </Suspense>
    );
  }
  return [
    {
      path: "/",
      Component: Host,
      children: [
        { path: "page", element: <HarnessLocation /> },
        { path: "*", element: <Outlet /> },
      ],
    },
  ];
}

/** Stubs `window.matchMedia` so the listed queries match and every other one does not. */
export function stubMatchMedia(matching: readonly string[]): void {
  vi.stubGlobal(
    "matchMedia",
    (query: string): MediaQueryList =>
      ({
        matches: matching.includes(query),
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  );
}
