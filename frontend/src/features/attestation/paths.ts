/**
 * Path constants for the attestation pages (PRP-130). Kept free of heavy imports so the shell can
 * reference routes without loading Fluent UI. The domain is a path segment of every API call,
 * never a query or body field.
 */
export const ATTESTATION_API = "/api/v1/catalog/attestations";

export const ATTESTATIONS_ROUTE = "attestations";
export const CAMPAIGNS_ROUTE = "attestations/campaigns";
export const CAMPAIGN_DETAIL_ROUTE = "attestations/campaigns/detail";
export const CAMPAIGN_PARAM = "campaign";

function domainBase(domain: string): string {
  return `${ATTESTATION_API}/domains/${encodeURIComponent(domain)}`;
}

export function campaignsPath(domain: string): string {
  return `${domainBase(domain)}/campaigns`;
}

export function campaignPath(domain: string, campaignId: string): string {
  return `${campaignsPath(domain)}/${encodeURIComponent(campaignId)}`;
}

export function evidencePath(domain: string, campaignId: string): string {
  return `${campaignPath(domain, campaignId)}/evidence`;
}

export function obligationsPath(domain: string): string {
  return `${domainBase(domain)}/obligations`;
}

export function attestPath(domain: string, attestationId: string): string {
  return `${obligationsPath(domain)}/${encodeURIComponent(attestationId)}/attest`;
}

export function campaignHref(domain: string, campaignId: string): string {
  const params = new URLSearchParams({ domain_id: domain, [CAMPAIGN_PARAM]: campaignId });
  return `/${CAMPAIGN_DETAIL_ROUTE}?${params.toString()}`;
}
