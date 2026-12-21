/**
 * Path constants for the card pages (PRP-131). Kept free of heavy imports so the shell can
 * reference routes without loading Fluent UI. The domain is a path segment of every API call,
 * never a query or body field.
 */
export const CARDS_API_PREFIX = "/api/v1/cards";
export const SAFETY_API_PREFIX = "/api/v1/evaluation/safety";

export const CARDS_ROUTE = "cards";
export const KIND_PARAM = "kind";
export const SUBJECT_PARAM = "subject";

export type CardKind = "agent-versions" | "model-deployments";

export const CARD_KINDS: readonly CardKind[] = ["agent-versions", "model-deployments"];

export function isCardKind(value: string | null): value is CardKind {
  return value === "agent-versions" || value === "model-deployments";
}

function domainBase(domain: string): string {
  return `${CARDS_API_PREFIX}/domains/${encodeURIComponent(domain)}`;
}

export function cardPath(domain: string, kind: CardKind, subject: string): string {
  return `${domainBase(domain)}/${kind}/${subject}`;
}

export function exportPath(domain: string, kind: CardKind, subject: string): string {
  return `${domainBase(domain)}/exports/${kind}/${subject}`;
}

export function recordsPath(domain: string, subject: string): string {
  return `${SAFETY_API_PREFIX}/domains/${encodeURIComponent(domain)}/subjects/${subject}/records`;
}

export function fromEvaluationPath(domain: string, subject: string, evaluationId: string): string {
  return `${recordsPath(domain, subject)}/from-evaluation/${evaluationId}`;
}

export function cardHref(domain: string, kind: CardKind, subject: string): string {
  const params = new URLSearchParams({
    domain_id: domain,
    [KIND_PARAM]: kind,
    [SUBJECT_PARAM]: subject,
  });
  return `/${CARDS_ROUTE}?${params.toString()}`;
}
