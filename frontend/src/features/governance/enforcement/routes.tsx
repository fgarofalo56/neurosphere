import type { RouteObject } from "react-router";
import type { NavItem } from "../../../app/routes";
import { EnforcementBindingsPage } from "./EnforcementBindingsPage";
import { GOVERNANCE_ENFORCEMENT_ROUTE } from "./paths";

export const governanceEnforcementRoutes: RouteObject[] = [
  { path: GOVERNANCE_ENFORCEMENT_ROUTE, element: <EnforcementBindingsPage /> },
];

/** Navigation is a usability aid only; the API needs `govpolicy.read` in the domain. */
export function governanceEnforcementNavItems(): NavItem[] {
  return [
    { to: `/${GOVERNANCE_ENFORCEMENT_ROUTE}`, label: "Enforcement", permission: "govpolicy.read" },
  ];
}
