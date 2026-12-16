import { MapHome } from "../../../features/overview/homes/map/MapHome";
import type { LayoutModule } from "../contract";
import { MapShell } from "./MapShell";
import { MAP_LAYOUT_READY } from "./ready";

/**
 * The Map layout (PRP-142 item 6): the estate map as the home, a task rail, the assistant in a
 * side panel. The registry imports this module only dynamically, so the home (which reaches the
 * lazily loaded estate canvas) stays out of the entry chunk and out of jsdom.
 */
export const mapLayoutModule: LayoutModule = {
  Shell: MapShell,
  Home: MapHome,
  ready: MAP_LAYOUT_READY,
};
