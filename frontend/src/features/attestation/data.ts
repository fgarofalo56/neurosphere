import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiClient, type ApiError } from "../../api/index.js";
import { attestPath, campaignPath, campaignsPath, evidencePath, obligationsPath } from "./paths";
import type {
  AttestBody,
  CampaignBody,
  CampaignList,
  CampaignView,
  EvidenceView,
  ObligationList,
  ObligationView,
} from "./types";

export const ATTESTATION_KEYS = {
  campaigns: "attestation-campaigns",
  campaign: "attestation-campaign",
  obligations: "attestation-obligations",
  evidence: "attestation-evidence",
} as const;

const ALL_KEYS = Object.values(ATTESTATION_KEYS);

export interface DomainParams {
  readonly domainId: string;
}

export interface CampaignParams extends DomainParams {
  readonly campaignId: string;
}

export interface ObligationParams extends DomainParams {
  readonly mine: boolean;
  readonly campaignId: string;
}

export const useCampaigns = createQueryHook<DomainParams, CampaignList>({
  key: ATTESTATION_KEYS.campaigns,
  fetcher: (client, p, signal) =>
    client.get<CampaignList>(campaignsPath(p.domainId), { limit: 200 }, signal),
});

export const useCampaign = createQueryHook<CampaignParams, CampaignView>({
  key: ATTESTATION_KEYS.campaign,
  fetcher: (client, p, signal) =>
    client.get<CampaignView>(campaignPath(p.domainId, p.campaignId), undefined, signal),
});

export const useObligations = createQueryHook<ObligationParams, ObligationList>({
  key: ATTESTATION_KEYS.obligations,
  fetcher: (client, p, signal) => {
    const query: Record<string, string | number> = { limit: 200 };
    if (p.mine) query.mine = "true";
    if (p.campaignId !== "") query.campaign_id = p.campaignId;
    return client.get<ObligationList>(obligationsPath(p.domainId), query, signal);
  },
});

export const useEvidence = createQueryHook<CampaignParams, EvidenceView>({
  key: ATTESTATION_KEYS.evidence,
  fetcher: (client, p, signal) =>
    client.get<EvidenceView>(evidencePath(p.domainId, p.campaignId), undefined, signal),
});

function useInvalidating<TVars, TData>(
  mutate: (client: ApiClient, vars: TVars) => Promise<TData>,
): UseMutationResult<TData, ApiError, TVars> {
  const client = useApiClient();
  const queryClient = useQueryClient();
  return useMutation<TData, ApiError, TVars>({
    mutationFn: (vars) => mutate(client, vars),
    onSuccess: async () => {
      await Promise.all(ALL_KEYS.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
}

export interface CreateCampaignVars extends DomainParams {
  readonly body: CampaignBody;
}

export interface MoveVars extends CampaignParams {
  readonly etag: string;
  readonly move: "activate" | "close";
}

export interface AttestVars extends DomainParams {
  readonly attestationId: string;
  readonly etag: string;
  readonly body: AttestBody;
}

export function useCreateCampaign(): UseMutationResult<CampaignView, ApiError, CreateCampaignVars> {
  return useInvalidating((client, v: CreateCampaignVars) =>
    client.post<CampaignView>(campaignsPath(v.domainId), v.body),
  );
}

export function useMoveCampaign(): UseMutationResult<CampaignView, ApiError, MoveVars> {
  return useInvalidating((client, v: MoveVars) =>
    client.request<CampaignView>({
      method: "POST",
      path: `${campaignPath(v.domainId, v.campaignId)}/${v.move}`,
      body: {},
      ifMatch: v.etag,
    }),
  );
}

export function useAttest(): UseMutationResult<ObligationView, ApiError, AttestVars> {
  return useInvalidating((client, v: AttestVars) =>
    client.request<ObligationView>({
      method: "POST",
      path: attestPath(v.domainId, v.attestationId),
      body: v.body,
      ifMatch: v.etag,
    }),
  );
}
