import { describe, expect, it } from "vitest";
import manifest from "../../../../app/route-manifest.json";
import { INSPECTOR_LINKS } from "./inspectorLinks";

describe("Map inspector links", () => {
  it("every link is a route in the route manifest", () => {
    const routes = new Set(manifest.routes);
    for (const [name, path] of Object.entries(INSPECTOR_LINKS)) {
      expect(routes.has(path), `${name}: ${path}`).toBe(true);
    }
  });

  it("keeps the five pages the inspector offers", () => {
    expect(INSPECTOR_LINKS).toEqual({
      cost: "/dashboards/cost",
      latency: "/dashboards/latency",
      recommendations: "/recommendations",
      replay: "/replay/traces",
      mapTable: "/map/table",
    });
  });
});
