import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { METRICS_ROUTE } from "./paths";
import { ProductMetricsPage } from "./ProductMetricsPage";
import { METRICS_STRINGS } from "./strings";

export const metricsRoutes: RouteObject[] = [
  { path: METRICS_ROUTE, element: <ProductMetricsPage /> },
];

/** Navigation is a usability aid only; the API decides access on every request. */
export function metricsNavItems(): NavItem[] {
  return [{ to: `/${METRICS_ROUTE}`, label: METRICS_STRINGS.navLabel, permission: "data.read" }];
}
