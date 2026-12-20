import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { RISK_ROUTE, RISK_SYSTEM_ROUTE } from "./paths";
import { RiskRegisterPage } from "./RiskRegisterPage";
import { RiskSystemPage } from "./RiskSystemPage";
import { STRINGS } from "./strings";

export const riskRoutes: RouteObject[] = [
  { path: RISK_ROUTE, element: <RiskRegisterPage /> },
  { path: RISK_SYSTEM_ROUTE, element: <RiskSystemPage /> },
];

/** Navigation is a usability aid only; the API decides access on every request. */
export function riskNavItems(): NavItem[] {
  return [{ to: `/${RISK_ROUTE}`, label: STRINGS.navLabel, permission: "risk.read" }];
}
