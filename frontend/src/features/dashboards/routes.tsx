import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { DashboardPage } from "./DashboardPage";
import { STRINGS } from "./strings";
import type { DashboardMetric } from "./types";

export interface DashboardDef {
  readonly path: string;
  readonly label: string;
  readonly summary: string;
  readonly metrics: readonly DashboardMetric[];
}

export const DASHBOARDS: readonly DashboardDef[] = [
  { path: "/dashboards/cost", label: "Cost", summary: STRINGS.summaries.cost, metrics: ["cost"] },
  {
    path: "/dashboards/latency",
    label: "Latency",
    summary: STRINGS.summaries.latency,
    metrics: ["latency", "errors"],
  },
  {
    path: "/dashboards/coverage",
    label: "Coverage",
    summary: STRINGS.summaries.coverage,
    metrics: ["coverage"],
  },
];

export const dashboardRoutes: RouteObject[] = DASHBOARDS.map((def) => ({
  path: def.path.replace(/^\//, ""),
  element: <DashboardPage title={def.label} metrics={def.metrics} summary={def.summary} />,
}));

/** Navigation is a usability aid only; the API decides access on every request. */
export function dashboardNavItems(): NavItem[] {
  return DASHBOARDS.map((def) => ({
    to: def.path,
    label: `${def.label} dashboard`,
    permission: "data.read",
  }));
}
