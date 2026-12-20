import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiClient, type ApiError } from "../../api/index.js";
import { ALERT_RULES_API, INCIDENTS_API, incidentPath, rulePath } from "./paths";
import type {
  IncidentDetailView,
  IncidentList,
  IncidentView,
  RuleCreateBody,
  RuleList,
  RuleView,
} from "./types";

export const INCIDENT_KEYS = {
  list: "incidents-list",
  detail: "incident-detail",
  rules: "alert-rules",
  byEntity: "incidents-by-entity",
} as const;

const ALL_KEYS = Object.values(INCIDENT_KEYS);

export interface ListParams {
  readonly domainId: string;
  readonly status: string;
  readonly severity: string;
  readonly source: string;
}

function listQuery(p: ListParams): Record<string, string | number> {
  const query: Record<string, string | number> = { limit: 200 };
  if (p.domainId !== "") query.domain = p.domainId;
  if (p.status !== "") query.status = p.status;
  if (p.severity !== "") query.severity = p.severity;
  if (p.source !== "") query.source = p.source;
  return query;
}

export const useIncidents = createQueryHook<ListParams, IncidentList>({
  key: INCIDENT_KEYS.list,
  fetcher: (client, p, signal) => client.get<IncidentList>(INCIDENTS_API, listQuery(p), signal),
});

export const useIncident = createQueryHook<{ readonly incidentId: string }, IncidentDetailView>({
  key: INCIDENT_KEYS.detail,
  fetcher: (client, p, signal) =>
    client.get<IncidentDetailView>(incidentPath(p.incidentId), undefined, signal),
});

/** Open incidents affecting one map node (PRP-77's incident view). */
export const useOpenIncidentsFor = createQueryHook<
  { readonly domainId: string; readonly entityId: string },
  IncidentList
>({
  key: INCIDENT_KEYS.byEntity,
  fetcher: (client, p, signal) =>
    client.get<IncidentList>(
      INCIDENTS_API,
      { domain: p.domainId, entity_id: p.entityId, status: "open", limit: 5 },
      signal,
    ),
});

export const useAlertRules = createQueryHook<Record<string, never>, RuleList>({
  key: INCIDENT_KEYS.rules,
  fetcher: (client, _p, signal) => client.get<RuleList>(ALERT_RULES_API, undefined, signal),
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

export type IncidentMove = "acknowledge" | "resolve" | "reopen";

export interface MoveVars {
  readonly incidentId: string;
  readonly etag: string;
  readonly move: IncidentMove;
}

export interface AssignVars {
  readonly incidentId: string;
  readonly etag: string;
  readonly ownerId: string;
}

export interface CommentVars {
  readonly incidentId: string;
  readonly etag: string;
  readonly text: string;
}

export function useMoveIncident(): UseMutationResult<IncidentView, ApiError, MoveVars> {
  return useInvalidating((client, v: MoveVars) =>
    client.request<IncidentView>({
      method: "POST",
      path: `${incidentPath(v.incidentId)}/${v.move}`,
      body: {},
      ifMatch: v.etag,
    }),
  );
}

export function useAssignIncident(): UseMutationResult<IncidentView, ApiError, AssignVars> {
  return useInvalidating((client, v: AssignVars) =>
    client.request<IncidentView>({
      method: "POST",
      path: `${incidentPath(v.incidentId)}/assign`,
      body: { owner_id: v.ownerId },
      ifMatch: v.etag,
    }),
  );
}

export function useCommentIncident(): UseMutationResult<IncidentView, ApiError, CommentVars> {
  return useInvalidating((client, v: CommentVars) =>
    client.request<IncidentView>({
      method: "POST",
      path: `${incidentPath(v.incidentId)}/comment`,
      body: { text: v.text },
      ifMatch: v.etag,
    }),
  );
}

export function useCreateRule(): UseMutationResult<RuleView, ApiError, RuleCreateBody> {
  return useInvalidating((client, body: RuleCreateBody) =>
    client.post<RuleView>(ALERT_RULES_API, body),
  );
}

export function useDisableRule(): UseMutationResult<
  RuleView,
  ApiError,
  { readonly ruleId: string; readonly etag: string }
> {
  return useInvalidating((client, v: { readonly ruleId: string; readonly etag: string }) =>
    client.request<RuleView>({
      method: "POST",
      path: `${rulePath(v.ruleId)}/disable`,
      body: {},
      ifMatch: v.etag,
    }),
  );
}
