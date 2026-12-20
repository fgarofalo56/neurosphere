/**
 * Path constants for the incident pages (PRP-132). Kept free of heavy imports so the shell and
 * the map can reference them without loading Fluent UI.
 */
export const INCIDENTS_API = "/api/v1/incidents";
export const ALERT_RULES_API = "/api/v1/admin/alert-rules";

export const INCIDENTS_ROUTE = "incidents";
export const INCIDENT_DETAIL_ROUTE = "incidents/detail";
export const ALERT_RULES_ROUTE = "incidents/rules";
export const INCIDENT_PARAM = "incident_id";

export function incidentPath(incidentId: string): string {
  return `${INCIDENTS_API}/${encodeURIComponent(incidentId)}`;
}

export function rulePath(ruleId: string): string {
  return `${ALERT_RULES_API}/${encodeURIComponent(ruleId)}`;
}

export function incidentHref(incidentId: string, domainId?: string): string {
  const params = new URLSearchParams();
  if (domainId !== undefined && domainId !== "") params.set("domain_id", domainId);
  params.set(INCIDENT_PARAM, incidentId);
  return `/${INCIDENT_DETAIL_ROUTE}?${params.toString()}`;
}

/**
 * The map of the incident's domain (links only: nothing is copied into the map). The map has no
 * URL parameter that selects a node yet, so the node itself is reached through its catalog entry.
 */
export function mapHref(domainId: string): string {
  return `/map?${new URLSearchParams({ domain_id: domainId }).toString()}`;
}
