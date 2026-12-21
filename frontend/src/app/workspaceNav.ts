import { useMemo } from "react";
// The shell and nav import ONLY light route modules (`paths.ts` / `routes.tsx`), never a feature
// `index.ts`: those pull in the WebGL map renderer and the chart sandbox, which crash jsdom.
import { actionsNavItems } from "../features/actions/routes";
import { adminCoreNavItems } from "../features/admin/routes";
import { auditNavItems } from "../features/audit/routes";
import { ACCESS_STRINGS } from "../features/catalog/access/strings";
import { CATALOG_ACCESS_ROUTE } from "../features/catalog/paths";
import {
  catalogExplorerNavItems,
  catalogGovernanceNavItems,
  catalogNavItems,
} from "../features/catalog/routes";
import { reviewQueueNavItems } from "../features/curation/routes";
import { dashboardNavItems } from "../features/dashboards/routes";
import { deployNavItems } from "../features/deploy/routes";
import { evaluationsNavItems } from "../features/evaluations/routes";
import { executionControlNavItems } from "../features/execution-control/routes";
import { federationNavItems } from "../features/federation/routes";
import { finopsNavItems } from "../features/finops/routes";
import { complianceNavItems } from "../features/compliance/routes";
import { gatewaysNavItems } from "../features/gateways/routes";
import { interactionsNavItems } from "../features/interactions/routes";
import { governanceEnforcementNavItems } from "../features/governance/enforcement/routes";
import { governancePolicyNavItems } from "../features/governance/policy/routes";
import { governanceTrailNavItems } from "../features/governance/trail/routes";
import { MAP_PATH } from "../features/map/paths";
import { MAP_TABLE_PATH } from "../features/map-table/paths";
import { mcpAdminNavItems } from "../features/mcp-admin/routes";
import { OVERVIEW_PATH } from "../features/overview/paths";
import { qualityNavItems } from "../features/quality/routes";
import { reconciliationNavItems } from "../features/reconciliation/routes";
import { recommendationNavItems } from "../features/recommendations/routes";
import { replayNavItems } from "../features/replay/routes";
import { riskNavItems } from "../features/risk/routes";
import { incidentNavItems } from "../features/incidents/routes";
import { attestationNavItems } from "../features/attestation/routes";
import { cardsNavItems } from "../features/cards/routes";
import { metricsNavItems } from "../features/metrics/routes";
import { REPORTS_LIST_ROUTE } from "../features/reports/paths";
import { reviewNavItems } from "../features/review/routes";
import { sandboxNavItems } from "../features/sandbox/routes";
import { useSandboxStore } from "../features/sandbox/store";
import { WORKSPACES } from "../features/workspaces/personas";
import type { NavGroup, NavItem } from "./navigation";

function inGroup(group: NavGroup, items: readonly NavItem[]): NavItem[] {
  return items.map((item) => ({ ...item, group }));
}

const FIND_AGENT_PATH = "/recommendations/find";

/**
 * Navigation entries, grouped. Visibility comes from what the server derived for the caller
 * (`/me/domains` and `/me/access`), never from raw token claims: every entry names the permission
 * its primary API call needs, so nobody is shown an entry whose API answers 403. Hiding an entry
 * is NOT authorization, the API decides.
 *
 * Adding a page is one import line above plus one spread line inside the array of the group it
 * belongs to (one `inGroup` call per group, in `NAV_GROUPS` order). Placement rules: agents, tools
 * and the map -> Agents; spend -> Cost & usage; evaluations -> Quality; work a person must decide
 * -> Review & curation; policy, interaction and audit records -> Governance; generated documents
 * -> Reports; deployment and tool servers -> Platform; product settings -> Admin.
 */
export function buildAppNavItems(): readonly NavItem[] {
  // `recommendationNavItems()` also returns "Find an agent", which is listed under Agents; any
  // other entry the feature adds stays under Quality.
  const recommendations = recommendationNavItems();
  const findAgent = recommendations.filter((i) => i.to === FIND_AGENT_PATH);
  const otherRecommendations = recommendations.filter((i) => i.to !== FIND_AGENT_PATH);
  return [
    { to: OVERVIEW_PATH, label: "Home", group: "Overview" },
    ...WORKSPACES.map((def): NavItem => ({
      to: def.path,
      label: def.label,
      group: "Overview",
      roles: [def.persona],
    })),
    ...inGroup("Cost & usage", [
      ...dashboardNavItems(),
      ...reconciliationNavItems(),
      ...finopsNavItems(),
      ...federationNavItems(),
    ]),
    ...inGroup("Agents", [
      { to: MAP_PATH, label: "Map", permission: "data.read" },
      { to: MAP_TABLE_PATH, label: "Map table", permission: "data.read" },
      ...replayNavItems(),
      ...catalogExplorerNavItems(),
      { to: `/${CATALOG_ACCESS_ROUTE}`, label: ACCESS_STRINGS.navLabel, permission: "data.read" },
      ...findAgent,
    ]),
    ...inGroup("Quality", [
      ...qualityNavItems(),
      ...otherRecommendations,
      ...evaluationsNavItems(),
      ...metricsNavItems(),
    ]),
    ...inGroup("Review & curation", [
      ...reviewNavItems(),
      ...actionsNavItems(),
      ...catalogGovernanceNavItems(),
      ...reviewQueueNavItems(),
    ]),
    ...inGroup("Governance", [
      ...gatewaysNavItems(),
      ...catalogNavItems(),
      ...auditNavItems(),
      ...interactionsNavItems(),
      ...governancePolicyNavItems(),
      ...governanceTrailNavItems(),
      ...governanceEnforcementNavItems(),
      ...complianceNavItems(),
      ...riskNavItems(),
      ...incidentNavItems(),
      ...attestationNavItems(),
      ...cardsNavItems(),
    ]),
    ...inGroup("Reports", [
      { to: `/${REPORTS_LIST_ROUTE}`, label: "Reports", permission: "data.read" },
    ]),
    ...inGroup("Platform", [
      ...deployNavItems(),
      ...executionControlNavItems(),
      // Cosmetic: the API requires config.manage on every MCP admin route.
      ...mcpAdminNavItems(),
    ]),
    ...inGroup("Admin", [...adminCoreNavItems()]),
  ];
}

/**
 * Hook form for `createAppRoutes({ useNavItems })`; the list is stable across renders. The
 * sandbox entry is listed only while sandbox mode is on. That is UX only: the route stays
 * registered and the API enforces access and isolation.
 */
export function useAppNavItems(): readonly NavItem[] {
  const base = useMemo(buildAppNavItems, []);
  const sandbox = useSandboxStore((s) => s.enabled);
  return useMemo(
    () => (sandbox ? [...base, ...inGroup("Overview", sandboxNavItems())] : base),
    [base, sandbox],
  );
}
