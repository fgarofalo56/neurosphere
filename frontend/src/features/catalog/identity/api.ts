import { createMutationHook, createQueryHook, type ApiClient } from "../../../api/index.js";
import { CATALOG_API_PREFIX } from "../paths";
import type { RunAsBody, SubjectIdentityResponse } from "./types";

export const IDENTITY_KEY = "catalog-identity-subject";

export function runAsPath(domain: string): string {
  return `${CATALOG_API_PREFIX}/identity/domains/${encodeURIComponent(domain)}/run-as`;
}

export function subjectIdentityPath(domain: string, entityId: string): string {
  return `${CATALOG_API_PREFIX}/identity/domains/${encodeURIComponent(domain)}/subjects/${encodeURIComponent(entityId)}`;
}

export interface SubjectParams {
  readonly domain: string;
  readonly entityId: string;
}

/** A subject's run-as identities, entitlements and collection state (audited read). */
export const useSubjectIdentities = createQueryHook<SubjectParams, SubjectIdentityResponse>({
  key: IDENTITY_KEY,
  fetcher: (client, p, signal) =>
    client.get<SubjectIdentityResponse>(
      subjectIdentityPath(p.domain, p.entityId),
      undefined,
      signal,
    ),
});

export interface DeclareVars {
  readonly domain: string;
  readonly body: RunAsBody;
}

export function declareRunAs(client: ApiClient, vars: DeclareVars): Promise<unknown> {
  return client.post<unknown>(runAsPath(vars.domain), vars.body);
}

/** Declares the identity a subject runs as (needs catalog.curate on the domain). */
export const useDeclareRunAs = createMutationHook<DeclareVars, unknown>({
  mutate: declareRunAs,
});
