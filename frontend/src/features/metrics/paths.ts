/**
 * Path constants for the product metrics page (PRP-134). Kept free of heavy imports so the app
 * shell can reference routes without loading Fluent UI. The domain is a path segment of the
 * domain call; the customer call carries no identifier at all.
 */
export const METRICS_API_PREFIX = "/api/v1/metrics/product";

export const METRICS_ROUTE = "metrics/product";

export function domainMetricsPath(domain: string): string {
  return `${METRICS_API_PREFIX}/domains/${encodeURIComponent(domain)}`;
}

export const CUSTOMER_METRICS_PATH = `${METRICS_API_PREFIX}/customer`;
