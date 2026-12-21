import type { RouteObject } from "react-router";
import { actionsRoutes } from "../features/actions";
import { catalogRoutes } from "../features/catalog";
import { copilotRoutes } from "../features/copilot";
import { dashboardRoutes } from "../features/dashboards";
import { gatewaysRoutes } from "../features/gateways";
import { mapRoutes } from "../features/map";
import { mapTableRoutes } from "../features/map-table";
import { mcpAdminRoutes } from "../features/mcp-admin";
import { replayRoutes } from "../features/replay";
import { reportsRoutes } from "../features/reports";
import { reviewRoutes } from "../features/review";
import { reconciliationRoutes } from "../features/reconciliation";
import { qualityRoutes } from "../features/quality";
import { recommendationRoutes } from "../features/recommendations";
import { sandboxRoutes } from "../features/sandbox";
import { workspaceRoutes } from "../features/workspaces";
// PRP-31: light route modules only (never a feature index).
import { catalogExplorerRoutes } from "../features/catalog/routes";
import { auditRoutes } from "../features/audit/routes";
import { interactionsRoutes } from "../features/interactions/routes";
import { governanceEnforcementRoutes } from "../features/governance/enforcement/routes";
import { governancePolicyRoutes } from "../features/governance/policy/routes";
import { governanceTrailRoutes } from "../features/governance/trail/routes";
import { curationRoutes } from "../features/curation/routes";
import { deployRoutes } from "../features/deploy/routes";
import { evaluationsRoutes } from "../features/evaluations/routes";
import { executionControlRoutes } from "../features/execution-control/routes";
import { federationRoutes } from "../features/federation/routes";
import { finopsRoutes } from "../features/finops/routes";
import { complianceRoutes } from "../features/compliance/routes";
import { adminCoreRoutes } from "../features/admin/routes";
import { adminSourcesRoutes } from "../features/admin/sources/routes";
import { riskRoutes } from "../features/risk/routes";
import { incidentRoutes } from "../features/incidents/routes";
import { attestationRoutes } from "../features/attestation/routes";
import { cardsRoutes } from "../features/cards/routes";
import { metricsRoutes } from "../features/metrics/routes";

/**
 * Every feature route the app registers as a child of the shell layout. The route manifest test
 * (route-manifest.test.ts) walks this list, so a new route must also be added to
 * route-manifest.json, which the accessibility suite reads.
 */
export const appRoutes: readonly RouteObject[] = [
  ...workspaceRoutes,
  ...dashboardRoutes,
  ...reconciliationRoutes,
  ...recommendationRoutes,
  ...qualityRoutes,
  ...actionsRoutes,
  ...gatewaysRoutes,
  ...catalogRoutes,
  ...reviewRoutes,
  ...mapRoutes,
  ...mapTableRoutes,
  ...replayRoutes,
  ...reportsRoutes,
  ...mcpAdminRoutes,
  ...copilotRoutes,
  ...sandboxRoutes,
  ...catalogExplorerRoutes,
  ...curationRoutes,
  ...auditRoutes,
  ...interactionsRoutes,
  ...governancePolicyRoutes,
  ...governanceTrailRoutes,
  ...governanceEnforcementRoutes,
  ...finopsRoutes,
  ...federationRoutes,
  ...deployRoutes,
  ...evaluationsRoutes,
  ...executionControlRoutes,
  ...complianceRoutes,
  ...adminCoreRoutes,
  ...adminSourcesRoutes,
  ...riskRoutes,
  ...incidentRoutes,
  ...attestationRoutes,
  ...cardsRoutes,
  ...metricsRoutes,
];
