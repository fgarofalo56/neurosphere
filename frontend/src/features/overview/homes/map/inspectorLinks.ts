import manifest from "../../../../app/route-manifest.json";
import { COST_DASHBOARD_PATH } from "../../../dashboards/paths";
import { MAP_TABLE_PATH } from "../../../map-table/paths";

/**
 * The pages the Map home's inspector links to ("Open full page"). Every path is checked against
 * the route manifest when the module loads, so a renamed or removed route fails the first test run
 * instead of leaving a dead link; the paths that have a shared constant use it.
 */
const KNOWN_ROUTES: ReadonlySet<string> = new Set(manifest.routes);

function route(pattern: string): string {
  if (!KNOWN_ROUTES.has(pattern)) {
    throw new Error(`Map inspector link ${pattern} is not a route in route-manifest.json`);
  }
  return pattern;
}

export const INSPECTOR_LINKS = {
  cost: route(COST_DASHBOARD_PATH),
  latency: route("/dashboards/latency"),
  recommendations: route("/recommendations"),
  replay: route("/replay/traces"),
  mapTable: route(MAP_TABLE_PATH),
} as const;
