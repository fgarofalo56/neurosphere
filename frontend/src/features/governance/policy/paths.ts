/**
 * Path constants for the governance policy pages (PRP-106). Kept free of heavy imports so the
 * app shell can reference routes without loading Fluent UI.
 *
 * API: `services/api/neurosphere_api/governance/policy/router.py`, prefix
 * `/api/v1/governance/policy`. The domain is the addressed resource (a path segment), never a
 * query parameter of the API; on app routes it is the shell's `domain_id`.
 */
import { entityHref } from "../../catalog/paths";
import { edgeHref } from "../../curation/paths";
import { AUDIT_DOMAIN_PARAM, AUDIT_ROUTE } from "../../audit/paths";

export const GOVPOLICY_API_PREFIX = "/api/v1/governance/policy";

// -- API paths ---------------------------------------------------------------------------------

function domainBase(domain: string): string {
  return `${GOVPOLICY_API_PREFIX}/domains/${encodeURIComponent(domain)}`;
}

export function policiesPath(domain: string): string {
  return `${domainBase(domain)}/policies`;
}

export function policyPath(domain: string, policyId: string): string {
  return `${policiesPath(domain)}/${encodeURIComponent(policyId)}`;
}

export function policyVersionsPath(domain: string, policyId: string): string {
  return `${policyPath(domain, policyId)}/versions`;
}

/** `PUT` with `If-Match`. */
export function policyDraftPath(domain: string, policyId: string): string {
  return `${policyPath(domain, policyId)}/draft`;
}

export function policyPublishPath(domain: string, policyId: string): string {
  return `${policyPath(domain, policyId)}/publish`;
}

export function policyRetirePath(domain: string, policyId: string): string {
  return `${policyPath(domain, policyId)}/retire`;
}

export function violationsPath(domain: string): string {
  return `${domainBase(domain)}/violations`;
}

export function violationPath(domain: string, violationId: string): string {
  return `${violationsPath(domain)}/${encodeURIComponent(violationId)}`;
}

export function exceptionRequestsPath(domain: string, violationId: string): string {
  return `${violationPath(domain, violationId)}/exception-requests`;
}

export function exceptionsPath(domain: string): string {
  return `${domainBase(domain)}/exceptions`;
}

export function bindingsPath(domain: string): string {
  return `${domainBase(domain)}/bindings`;
}

/** Not domain-scoped: rule kind availability, latest runs and the point capability table. */
export function statusPath(): string {
  return `${GOVPOLICY_API_PREFIX}/status`;
}

// -- App routes (no leading slash, like the other features) -------------------------------------

export const GOVPOLICY_POLICIES_ROUTE = "governance/policies";
export const GOVPOLICY_POLICY_ROUTE = "governance/policy";
export const GOVPOLICY_EDIT_ROUTE = "governance/policy/edit";
export const GOVPOLICY_VIOLATIONS_ROUTE = "governance/violations";
export const GOVPOLICY_VIOLATION_ROUTE = "governance/violation";
export const GOVPOLICY_EXCEPTIONS_ROUTE = "governance/exceptions";

export const GOVPOLICY_DOMAIN_PARAM = "domain_id";
export const GOVPOLICY_POLICY_PARAM = "policy_id";
export const GOVPOLICY_VERSION_PARAM = "version";
export const GOVPOLICY_VIOLATION_PARAM = "violation_id";

function href(route: string, params: Record<string, string | number | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) query.set(key, String(value));
  }
  return `/${route}?${query.toString()}`;
}

export function policiesHref(domain: string): string {
  return href(GOVPOLICY_POLICIES_ROUTE, { [GOVPOLICY_DOMAIN_PARAM]: domain });
}

export function policyHref(domain: string, policyId: string, version?: number): string {
  return href(GOVPOLICY_POLICY_ROUTE, {
    [GOVPOLICY_DOMAIN_PARAM]: domain,
    [GOVPOLICY_POLICY_PARAM]: policyId,
    [GOVPOLICY_VERSION_PARAM]: version,
  });
}

/** No policy id means a new policy. */
export function policyEditHref(domain: string, policyId?: string): string {
  return href(GOVPOLICY_EDIT_ROUTE, {
    [GOVPOLICY_DOMAIN_PARAM]: domain,
    [GOVPOLICY_POLICY_PARAM]: policyId,
  });
}

export function violationsHref(domain: string): string {
  return href(GOVPOLICY_VIOLATIONS_ROUTE, { [GOVPOLICY_DOMAIN_PARAM]: domain });
}

export function violationHref(domain: string, violationId: string): string {
  return href(GOVPOLICY_VIOLATION_ROUTE, {
    [GOVPOLICY_DOMAIN_PARAM]: domain,
    [GOVPOLICY_VIOLATION_PARAM]: violationId,
  });
}

export function exceptionsHref(domain: string): string {
  return href(GOVPOLICY_EXCEPTIONS_ROUTE, { [GOVPOLICY_DOMAIN_PARAM]: domain });
}

// -- Links to other features ----------------------------------------------------------------

/** HITL review item (`/review/item?item_id=`). */
export function reviewItemHref(itemId: string): string {
  return href("review/item", { item_id: itemId });
}

/** Action intent detail (`/actions/detail?intent_id=`). */
export function actionIntentHref(intentId: string): string {
  return href("actions/detail", { intent_id: intentId });
}

/** One interaction, metadata only (PRP-104 page). */
export function interactionHref(domain: string, interactionId: string): string {
  return href("interactions", { domain_id: domain, interaction_id: interactionId });
}

/** The audit page for the domain; the record id is shown as text next to the link. */
export function auditHref(domain: string): string {
  return href(AUDIT_ROUTE, { [AUDIT_DOMAIN_PARAM]: domain });
}

/**
 * Evidence reference -> app link. Only the four kinds with a page are linked; every other kind
 * (`aggregate_window`, `telemetry_event`, `budget_status`, an unknown one) is `null`, and the
 * page renders the id as text.
 */
export function evidenceHref(domain: string, kind: string, ref: string): string | null {
  switch (kind) {
    case "catalog_entity":
      return entityHref(ref);
    case "relation":
      return edgeHref(ref);
    case "interaction_record":
      return interactionHref(domain, ref);
    case "audit_record":
      return auditHref(domain);
    default:
      return null;
  }
}
