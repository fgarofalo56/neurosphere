/**
 * Path constants for the chargeback page (PRP-134). Kept free of heavy imports so the app shell
 * can reference routes without loading Fluent UI. The domain is a path segment of every API call,
 * never a query or body field.
 */
export const CHARGEBACK_API_PREFIX = "/api/v1/finops/chargeback";

export const CHARGEBACK_ROUTE = "finops/chargeback";

function domainBase(domain: string): string {
  return `${CHARGEBACK_API_PREFIX}/domains/${encodeURIComponent(domain)}/cost-centers`;
}

export function chargebackPath(domain: string): string {
  return domainBase(domain);
}

export function chargebackExportPath(domain: string): string {
  return `${domainBase(domain)}/export`;
}
