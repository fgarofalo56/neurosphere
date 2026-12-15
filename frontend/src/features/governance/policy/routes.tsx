import type { RouteObject } from "react-router";
import type { NavItem } from "../../../app/routes";
import { ExceptionsPage } from "./ExceptionsPage";
import { PoliciesPage } from "./PoliciesPage";
import { PolicyEditorPage } from "./PolicyEditorPage";
import { PolicyPage } from "./PolicyPage";
import { ViolationPage } from "./ViolationPage";
import { ViolationsPage } from "./ViolationsPage";
import {
  GOVPOLICY_EDIT_ROUTE,
  GOVPOLICY_EXCEPTIONS_ROUTE,
  GOVPOLICY_POLICIES_ROUTE,
  GOVPOLICY_POLICY_ROUTE,
  GOVPOLICY_VIOLATIONS_ROUTE,
  GOVPOLICY_VIOLATION_ROUTE,
} from "./paths";

export const governancePolicyRoutes: RouteObject[] = [
  { path: GOVPOLICY_POLICIES_ROUTE, element: <PoliciesPage /> },
  { path: GOVPOLICY_POLICY_ROUTE, element: <PolicyPage /> },
  { path: GOVPOLICY_EDIT_ROUTE, element: <PolicyEditorPage /> },
  { path: GOVPOLICY_VIOLATIONS_ROUTE, element: <ViolationsPage /> },
  { path: GOVPOLICY_VIOLATION_ROUTE, element: <ViolationPage /> },
  { path: GOVPOLICY_EXCEPTIONS_ROUTE, element: <ExceptionsPage /> },
];

/**
 * Navigation is a usability aid only; the API decides access on every request. Each entry names
 * `govpolicy.read` so nobody is shown a page whose API answers 403 (issue 540 supersedes the
 * PRP-106 clarification 8 rule of no client gate).
 */
export function governancePolicyNavItems(): NavItem[] {
  return [
    { to: `/${GOVPOLICY_POLICIES_ROUTE}`, label: "Policies", permission: "govpolicy.read" },
    { to: `/${GOVPOLICY_VIOLATIONS_ROUTE}`, label: "Violations", permission: "govpolicy.read" },
    {
      to: `/${GOVPOLICY_EXCEPTIONS_ROUTE}`,
      label: "Policy exceptions",
      permission: "govpolicy.read",
    },
  ];
}
