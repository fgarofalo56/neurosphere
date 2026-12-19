/**
 * Paths for the customer labels admin page (PRP-120 item 6). Free of heavy imports so the areas
 * list and the route table can reference them without loading Fluent UI.
 *
 * API (services/api/openapi.json, PRP-120 item 5): the domain goes in the path, never in a query
 * or body.
 * - GET /api/v1/catalog/labels/domains/{domain}/status          (data.read)
 * - GET /api/v1/catalog/labels/domains/{domain}/mappings        (data.read)
 * - GET /api/v1/catalog/labels/domains/{domain}/unmapped        (data.read)
 * - PUT /api/v1/catalog/labels/domains/{domain}/mappings/{id}   (catalog.curate, If-Match)
 */
export const ADMIN_LABELS_ROUTE = "admin/labels";
export const LABELS_API = "/api/v1/catalog/labels";

function base(domain: string): string {
  return `${LABELS_API}/domains/${encodeURIComponent(domain)}`;
}

export const labelPaths = {
  status: (domain: string): string => `${base(domain)}/status`,
  mappings: (domain: string): string => `${base(domain)}/mappings`,
  unmapped: (domain: string): string => `${base(domain)}/unmapped`,
  mapping: (domain: string, mappingId: string): string =>
    `${base(domain)}/mappings/${encodeURIComponent(mappingId)}`,
};
