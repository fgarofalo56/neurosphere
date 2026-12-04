/**
 * Path constants for the quarantine admin page (PRP-79 item 4). Kept free of heavy imports so the
 * areas list and the route table can reference them without loading Fluent UI.
 *
 * API (services/api/openapi.json, PRP-79 item 3), all GET and read-only; both need customer-level
 * `config.manage`:
 * - GET /api/v1/admin/quarantine?reason&date&limit&cursor
 * - GET /api/v1/admin/quarantine/{doc_id}
 */
export const ADMIN_QUARANTINE_ROUTE = "admin/quarantine";
export const ADMIN_QUARANTINE_API = "/api/v1/admin/quarantine";

export const quarantinePaths = {
  list: (): string => ADMIN_QUARANTINE_API,
  record: (docId: string): string => `${ADMIN_QUARANTINE_API}/${encodeURIComponent(docId)}`,
};
