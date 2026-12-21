import { describe, expect, it } from "vitest";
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
import { handle as catalogIdentity } from "./catalog-identity.ts";
import { handle as catalogLabels } from "./catalog-labels.ts";
import { handle as catalogLineageExport } from "./catalog-lineage-export.ts";
import { handle as catalogRegistration } from "./catalog-registration.ts";
import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";
import { handle as curation } from "./curation.ts";
import { handle as deploy } from "./deploy.ts";
import { handle as evaluations } from "./evaluations.ts";
import { handle as executionControl } from "./execution-control.ts";
import { handle as federation } from "./federation.ts";
import { handle as finops } from "./finops.ts";
import { handle as interactions } from "./interactions.ts";
import { handle as governancePolicy } from "./governance-policy.ts";
import { handle as governanceTrail } from "./governance-trail.ts";
import { handle as governanceEnforcement } from "./governance-enforcement.ts";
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
import { FEATURE_HANDLERS, dispatchFeatureMocks } from "./index.ts";

// Placeholders never touch the context, so an empty object stands in for a request.
const ctx = {} as unknown as FeatureMockContext;

describe("feature mock registry", () => {
  it("lists every feature once, curation before catalog", () => {
    expect(FEATURE_HANDLERS).toEqual([
      agentMatch,
      curation,
      catalogAccess,
      catalogAccessCould,
      catalogLabels,
      catalogLineageExport,
      catalogApproval,
      catalogRegistration,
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
      adminSources,
      sourceStatus,
      capture,
      notifications,
      adminQuarantine,
      adminCoverage,
      interactions,
      governancePolicy,
      governanceTrail,
      governanceEnforcement,
      risk,
      incidentTickets,
      incidents,
      attestation,
      cards,
      chargeback,
      productMetrics,
      adminLifecycle,
      adminCore,
      mapTopology,
    ]);
    expect(new Set(FEATURE_HANDLERS).size).toBe(FEATURE_HANDLERS.length);
    expect(FEATURE_HANDLERS.indexOf(curation)).toBeLessThan(FEATURE_HANDLERS.indexOf(catalog));
  });

  it("placeholder modules return false", () => {
    for (const handler of FEATURE_HANDLERS) expect(handler(ctx)).toBe(false);
    expect(dispatchFeatureMocks(ctx)).toBe(false);
  });

  it("dispatches in order and stops at the first handler that answers", () => {
    const calls: string[] = [];
    const make =
      (name: string, answers: boolean): FeatureMockHandler =>
      () => {
        calls.push(name);
        return answers;
      };
    const handled = dispatchFeatureMocks(ctx, [make("a", false), make("b", true), make("c", true)]);
    expect(handled).toBe(true);
    expect(calls).toEqual(["a", "b"]);
  });
});
