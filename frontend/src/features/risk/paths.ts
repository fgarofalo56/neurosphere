/**
 * Path constants for the AI system register pages (PRP-127). Kept free of heavy imports so the
 * shell can reference routes without loading Fluent UI. The domain is a path segment of every
 * API call, never a query or body field.
 */
export const RISK_API_PREFIX = "/api/v1/risk";

export const RISK_ROUTE = "risk";
export const RISK_SYSTEM_ROUTE = "risk/system";
export const RISK_SYSTEM_PARAM = "system";

function domainBase(domain: string): string {
  return `${RISK_API_PREFIX}/domains/${encodeURIComponent(domain)}`;
}

export function systemsPath(domain: string): string {
  return `${domainBase(domain)}/systems`;
}

export function systemPath(domain: string, systemId: string): string {
  return `${systemsPath(domain)}/${encodeURIComponent(systemId)}`;
}

export function determinationsPath(domain: string, systemId: string): string {
  return `${systemPath(domain, systemId)}/determinations`;
}

export function assessmentsPath(domain: string, systemId: string): string {
  return `${systemPath(domain, systemId)}/assessments`;
}

export function assessmentVersionPath(
  domain: string,
  systemId: string,
  assessmentId: string,
  version: number,
): string {
  return `${assessmentsPath(domain, systemId)}/${encodeURIComponent(assessmentId)}/versions/${version}`;
}

export function questionnairePath(templateId: string): string {
  return `${RISK_API_PREFIX}/questionnaires/${encodeURIComponent(templateId)}`;
}

export function systemHref(domain: string, systemId: string): string {
  const params = new URLSearchParams({ domain_id: domain, [RISK_SYSTEM_PARAM]: systemId });
  return `/${RISK_SYSTEM_ROUTE}?${params.toString()}`;
}
