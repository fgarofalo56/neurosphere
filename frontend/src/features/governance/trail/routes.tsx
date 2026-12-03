import type { RouteObject } from "react-router";
import type { NavItem } from "../../../app/routes";
import { GOVERNANCE_TRAIL_ROUTE } from "./paths";
import { TrailPage } from "./TrailPage";

export const governanceTrailRoutes: RouteObject[] = [
  { path: GOVERNANCE_TRAIL_ROUTE, element: <TrailPage /> },
];

/** Navigation is a usability aid only; the API needs `audit.read` on the violation's domain. */
export function governanceTrailNavItems(): NavItem[] {
  return [
    { to: `/${GOVERNANCE_TRAIL_ROUTE}`, label: "Governance trail", roles: ["Auditor", "Admin"] },
  ];
}
