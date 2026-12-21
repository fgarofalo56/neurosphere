import { handle as adminCore } from "./admin-core.ts";
import { handle as adminCoverage } from "./admin-coverage.ts";
import { handle as adminLifecycle } from "./admin-lifecycle.ts";
import { handle as adminQuarantine } from "./admin-quarantine.ts";
import { handle as adminSources } from "./admin-sources.ts";
import { handle as agentMatch } from "./agent-match.ts";
import { handle as audit } from "./audit.ts";
import { handle as capture } from "./capture.ts";
import { handle as catalog } from "./catalog.ts";
import { handle as catalogApproval } from "./catalog-approval.ts";
import { handle as catalogAccess } from "./catalog-access.ts";
import { handle as catalogAccessCould } from "./catalog-access-could.ts";
import { handle as catalogLabels } from "./catalog-labels.ts";
import { handle as catalogLineageExport } from "./catalog-lineage-export.ts";
import { handle as catalogIdentity } from "./catalog-identity.ts";
import { handle as catalogRegistration } from "./catalog-registration.ts";
import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";
import { handle as curation } from "./curation.ts";
import { handle as deploy } from "./deploy.ts";
import { handle as evaluations } from "./evaluations.ts";
import { handle as executionControl } from "./execution-control.ts";
import { handle as federation } from "./federation.ts";
import { handle as finops } from "./finops.ts";
import { handle as interactions } from "./interactions.ts";
import { handle as governanceEnforcement } from "./governance-enforcement.ts";
import { handle as governancePolicy } from "./governance-policy.ts";
import { handle as governanceTrail } from "./governance-trail.ts";
import { handle as compliance } from "./compliance.ts";
import { handle as mapTopology } from "./map-topology.ts";
import { handle as notifications } from "./notifications.ts";
import { handle as risk } from "./risk.ts";
import { handle as incidentTickets } from "./incident-tickets.ts";
import { handle as incidents } from "./incidents.ts";
import { handle as attestation } from "./attestation.ts";
import { handle as cards } from "./cards.ts";
import { handle as chargeback } from "./chargeback.ts";
import { handle as productMetrics } from "./product-metrics.ts";
import { handle as roleMapping } from "./role-mapping.ts";
import { handle as sourceStatus } from "./sourceStatus.ts";

export type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-31 feature mocks in dispatch order. Curation comes before catalog because its paths
 * (`/catalog/curation/...`, `/catalog/domains/{d}/curation/...`) sit under the catalog prefix.
 * Lanes edit their own module, never this list.
 */
export const FEATURE_HANDLERS: readonly FeatureMockHandler[] = [
  // First: owns `/recommendations/domains/{d}/match*`.
  agentMatch,
  curation,
  // Before catalog: serves the grounding_source entity list the catalog mock does not seed.
  catalogAccess,
  // PRP-119: `/catalog/access/could` only.
  catalogAccessCould,
  // PRP-120: `/catalog/labels/**` only; before catalog.
  catalogLabels,
  // PRP-121: `/catalog/lineage-export/**` only; before catalog.
  catalogLineageExport,
  catalogApproval,
  // PRP-76: `/catalog/versions*` and `/catalog/edge-assertions`; before catalog.
  catalogRegistration,
  // PRP-118: `/catalog/identity/**` only; before catalog.
  catalogIdentity,
  catalog,
  audit,
  finops,
  federation,
  deploy,
  evaluations,
  executionControl,
  compliance,
  roleMapping,
  // Before adminCore: it answers `/admin/system/**`, and this module owns `/settings/{key}`.
  adminSources,
  sourceStatus,
  // PRP-103 item 5: `/admin/interactions/capture-*` only; before adminCore.
  capture,
  // PRP-107 item 7: `/admin/notifications/**` only; before adminCore.
  notifications,
  // PRP-79 item 4: `/admin/quarantine**` only; before adminCore.
  adminQuarantine,
  // PRP-117 item 6: `/admin/sources/coverage` only; before adminSources and adminCore.
  adminCoverage,
  // PRP-104 item 6: `/api/v1/domains/{d}/interactions*` and `/interaction-exports*` only.
  interactions,
  // PRP-106 item 1: `/api/v1/governance/policy/**` only.
  governancePolicy,
  // PRP-109 item 3: `/api/v1/governance/trail` only.
  governanceTrail,
  // PRP-112 item 6: `/api/v1/governance/enforcement/gateway/**` only.
  governanceEnforcement,
  // PRP-127 item 6: `/api/v1/risk/**` only.
  risk,
  // PRP-133 item 6: `/api/v1/incidents/{id}/tickets[/draft|/link]` only; before incidents.
  incidentTickets,
  // PRP-132 item 5: `/api/v1/incidents/**` and `/api/v1/admin/alert-rules/**`; before adminCore.
  incidents,
  // PRP-130: `/api/v1/catalog/attestations/**`; before the catalog handler.
  attestation,
  // PRP-131 item 6: `/api/v1/cards/**` and `/api/v1/evaluation/safety/**` only.
  cards,
  // PRP-134 item 6: `/api/v1/finops/chargeback/**` and `/api/v1/metrics/product/**` only.
  chargeback,
  productMetrics,
  // PRP-83 item 5: `/api/v1/lifecycle/**` and `/api/v1/admin/platform/residency`; before adminCore.
  adminLifecycle,
  adminCore,
  // PRP-77: answers only the map-incident fixture domain family; passes everything else.
  mapTopology,
];

/** Runs the handlers in order; true when one answered the request. */
export function dispatchFeatureMocks(
  ctx: FeatureMockContext,
  handlers: readonly FeatureMockHandler[] = FEATURE_HANDLERS,
): boolean {
  for (const handler of handlers) {
    if (handler(ctx)) return true;
  }
  return false;
}
