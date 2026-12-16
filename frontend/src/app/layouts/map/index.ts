import { MapHome } from "../../../features/overview/homes/map/MapHome";
import type { LayoutModule } from "../contract";
import { PlaceholderShell } from "../shared/PlaceholderShell";
import { MAP_LAYOUT_READY } from "./ready";

/**
 * Placeholder created by PRP-142 item 1. Item 6 owns this folder: it replaces the shell and the
 * home and sets `MAP_LAYOUT_READY` (./ready.ts) once the Map layout is complete. The registry
 * imports this module only dynamically.
 */
export const mapLayoutModule: LayoutModule = {
  Shell: PlaceholderShell,
  Home: MapHome,
  ready: MAP_LAYOUT_READY,
};
