/**
 * Path constants for the governance trail page (PRP-109 item 3). Kept free of heavy imports so
 * the app shell and the violation page can reference the route without loading Fluent UI.
 *
 * API: `GET /api/v1/governance/trail?violation_id=<uuid>`
 * (`services/api/neurosphere_api/governance/trail/router.py`). The response is metadata only:
 * ids, timestamps and actor pseudonyms, never interaction content.
 */
export const GOVERNANCE_TRAIL_API = "/api/v1/governance/trail";

export const GOVERNANCE_TRAIL_ROUTE = "governance/trail";
export const GOVERNANCE_TRAIL_VIOLATION_PARAM = "violation_id";

export function governanceTrailPath(): string {
  return GOVERNANCE_TRAIL_API;
}

/** App link (not API) to the trail of one violation. */
export function trailHref(violationId: string): string {
  const query = new URLSearchParams({ [GOVERNANCE_TRAIL_VIOLATION_PARAM]: violationId });
  return `/${GOVERNANCE_TRAIL_ROUTE}?${query.toString()}`;
}
