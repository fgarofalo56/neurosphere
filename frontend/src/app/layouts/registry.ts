import { lazy } from "react";
import { DEFAULT_LAYOUT_ID, UI_LAYOUT_IDS, type LayoutId } from "../../design-system/layouts";
import { briefingLayoutModule } from "./briefing";
import { classicLayoutModule } from "./classic";
import { consoleLayoutModule } from "./console";
import type { LayoutModule } from "./contract";
import { MAP_LAYOUT_READY } from "./map/ready";

/**
 * The Map module behind a dynamic import: its home pulls in the map renderer (sigma), which must
 * stay out of the entry chunk and out of jsdom. Readiness is known without loading it.
 */
const loadMap = () => import("./map");

const mapLayoutLazy: LayoutModule = {
  Shell: lazy(() => loadMap().then((m) => ({ default: m.mapLayoutModule.Shell }))),
  Home: lazy(() => loadMap().then((m) => ({ default: m.mapLayoutModule.Home }))),
  ready: MAP_LAYOUT_READY,
};

/** Every layout id mapped to its module. Owned by PRP-142 item 1 (and item 12). */
export const LAYOUT_MODULES: Readonly<Record<LayoutId, LayoutModule>> = {
  classic: classicLayoutModule,
  console: consoleLayoutModule,
  briefing: briefingLayoutModule,
  map: mapLayoutLazy,
};

/** Layouts a user may choose: those whose module says `ready: true`, in registry order. */
export function selectableLayoutIds(): LayoutId[] {
  return UI_LAYOUT_IDS.filter((id) => LAYOUT_MODULES[id].ready);
}

/** The module for `id`; a layout that is not ready falls back to the default layout's module. */
export function getLayoutModule(id: LayoutId): LayoutModule {
  const module = LAYOUT_MODULES[id];
  return module.ready ? module : LAYOUT_MODULES[DEFAULT_LAYOUT_ID];
}
