import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { AlertRulesPage } from "./AlertRulesPage";
import { IncidentDetailPage } from "./IncidentDetailPage";
import { IncidentsPage } from "./IncidentsPage";
import { ALERT_RULES_ROUTE, INCIDENTS_ROUTE, INCIDENT_DETAIL_ROUTE } from "./paths";
import { STRINGS } from "./strings";

export const incidentRoutes: RouteObject[] = [
  { path: INCIDENTS_ROUTE, element: <IncidentsPage /> },
  { path: INCIDENT_DETAIL_ROUTE, element: <IncidentDetailPage /> },
  { path: ALERT_RULES_ROUTE, element: <AlertRulesPage /> },
];

/** Navigation is a usability aid only; the API decides access on every request. */
export function incidentNavItems(): NavItem[] {
  return [{ to: `/${INCIDENTS_ROUTE}`, label: STRINGS.navLabel, permission: "data.read" }];
}
