/**
 * Path constants for the holds and data-subject requests admin page (PRP-83 item 5). Kept free of
 * heavy imports so the areas list and the route table can reference them without Fluent UI.
 *
 * API (services/api/openapi.json): the lifecycle routes need customer-level `lifecycle.manage`,
 * the residency report needs customer-level `config.manage`.
 * - GET /api/v1/lifecycle/status, GET|POST /holds, DELETE /holds/{hold_id}
 * - GET|POST /api/v1/lifecycle/requests
 * - GET /api/v1/admin/platform/residency (read only)
 */
export const ADMIN_LIFECYCLE_ROUTE = "admin/lifecycle";
export const LIFECYCLE_API = "/api/v1/lifecycle";
export const RESIDENCY_API = "/api/v1/admin/platform/residency";

export const lifecyclePaths = {
  status: (): string => `${LIFECYCLE_API}/status`,
  holds: (): string => `${LIFECYCLE_API}/holds`,
  hold: (holdId: string): string => `${LIFECYCLE_API}/holds/${encodeURIComponent(holdId)}`,
  requests: (): string => `${LIFECYCLE_API}/requests`,
  residency: (): string => RESIDENCY_API,
};
