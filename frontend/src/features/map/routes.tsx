import type { ReactElement } from "react";
import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { LoadingState } from "../../design-system";
import { MAP_PATH } from "./paths";
import { STRINGS } from "./strings";

export { MAP_PATH };

/** Shown while the map chunk (sigma, graphology, the renderer) is being fetched. */
function MapRouteLoading(): ReactElement {
  return (
    <div aria-busy="true" data-testid="map-route-loading">
      <LoadingState label={STRINGS.loading} rows={4} />
    </div>
  );
}

/**
 * The page is a lazy route: `MapPage` (and with it sigma and graphology) is fetched when the route
 * is first matched, so it stays out of the entry chunk. Nothing in this file may import the page
 * or the renderer statically.
 */
export const mapRoutes: RouteObject[] = [
  {
    path: MAP_PATH.replace(/^\//, ""),
    lazy: async () => {
      const { MapPage } = await import("./MapPage");
      return { Component: MapPage };
    },
    HydrateFallback: MapRouteLoading,
  },
];

/** Navigation is a usability aid only; the API decides access on every request. */
export function mapNavItems(): NavItem[] {
  return [{ to: MAP_PATH, label: "Map", permission: "data.read" }];
}
