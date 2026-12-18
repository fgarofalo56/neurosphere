/**
 * API paths of the tool-call guard rows (PRP-113 item 6):
 * `/api/v1/governance/enforcement/tools/domains/{domain}/{bindings,decisions/summary}`
 * (`services/api/neurosphere_api/governance/enforcement/tools/router.py`).
 */
export const TOOL_GUARD_API = "/api/v1/governance/enforcement/tools";

export function toolBindingsPath(domainId: string): string {
  return `${TOOL_GUARD_API}/domains/${encodeURIComponent(domainId)}/bindings`;
}

export function toolDecisionSummaryPath(domainId: string): string {
  return `${TOOL_GUARD_API}/domains/${encodeURIComponent(domainId)}/decisions/summary`;
}
