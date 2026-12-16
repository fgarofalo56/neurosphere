/**
 * Light entry of the map feature: routes, paths and the lazy estate canvas. It must not import the
 * page or the renderer statically (sigma and graphology stay out of the entry chunk). The page
 * itself is reached only through the route's `lazy` import.
 */
export { MAP_PATH, mapNavItems, mapRoutes } from "./routes";
export {
  EstateMap,
  type EstateMapHandle,
  type EstateMapProps,
  type EstateSelection,
} from "./estate";
export { useMapFilters, type UseMapFilters } from "./filters/useMapFilters";
