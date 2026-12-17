/**
 * Path constants for the enforcement bindings page (PRP-112 item 6). Kept free of heavy imports
 * so the app shell can reference the route without loading Fluent UI.
 *
 * API: `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings[/{id}[/apply|remove|
 * record|check]]` (`services/api/neurosphere_api/governance/enforcement/gateway/router.py`).
 */
export const GOVERNANCE_ENFORCEMENT_API = "/api/v1/governance/enforcement/gateway";
export const GOVERNANCE_ENFORCEMENT_ROUTE = "governance/enforcement";

export type BindingVerb = "apply" | "remove" | "record" | "check";

export function enforcementBindingsPath(domainId: string): string {
  return `${GOVERNANCE_ENFORCEMENT_API}/domains/${encodeURIComponent(domainId)}/bindings`;
}

export function enforcementBindingPath(
  domainId: string,
  bindingId: string,
  verb?: BindingVerb,
): string {
  const base = `${enforcementBindingsPath(domainId)}/${encodeURIComponent(bindingId)}`;
  return verb === undefined ? base : `${base}/${verb}`;
}

/** App link (not API) to the bindings of one domain. */
export function enforcementHref(domainId: string): string {
  const query = new URLSearchParams({ domain_id: domainId });
  return `/${GOVERNANCE_ENFORCEMENT_ROUTE}?${query.toString()}`;
}
