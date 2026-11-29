import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
  type InfiniteData,
  type UseInfiniteQueryResult,
  type UseMutationResult,
} from "@tanstack/react-query";
import {
  createQueryHook,
  useApiClient,
  type ApiClient,
  type ApiError,
  type QueryParams,
} from "../../../api/index.js";
import {
  bindingsPath,
  exceptionRequestsPath,
  exceptionsPath,
  policiesPath,
  policyDraftPath,
  policyPath,
  policyPublishPath,
  policyRetirePath,
  policyVersionsPath,
  statusPath,
  violationPath,
  violationsPath,
} from "./paths";
import type {
  ActionView,
  BindingList,
  EnforcementPoint,
  ExceptionFilters,
  ExceptionList,
  ExceptionRequestBody,
  ExceptionRequestView,
  ExceptionView,
  GovernanceStatusView,
  PolicyCreateBody,
  PolicyDraftBody,
  PolicyList,
  PolicyStageBody,
  PolicyView,
  VersionList,
  ViolationFilters,
  ViolationList,
  ViolationView,
} from "./types";

/**
 * Query and mutation hooks over the governance policy API. The domain is a path segment, never a
 * scope parameter; the server authorizes it. Nothing is written client-side except through these
 * server calls: a mutation's result is shown as the server returned it and every dependent query
 * is invalidated, so a screen never keeps a state the server did not confirm.
 */
export const PAGE_SIZE = 25;

/** Query cache keys; mutations invalidate by these prefixes. */
export const GOVPOLICY_KEYS = {
  policies: "govpolicy-policies",
  policy: "govpolicy-policy",
  versions: "govpolicy-versions",
  violations: "govpolicy-violations",
  violation: "govpolicy-violation",
  exceptions: "govpolicy-exceptions",
  bindings: "govpolicy-bindings",
  status: "govpolicy-status",
} as const;

export interface CursorPage<T> {
  readonly items: readonly T[];
  readonly next_cursor: string | null;
}

/** The server cursor pages, flattened. */
export function flattenCursorPages<T>(
  data: InfiniteData<CursorPage<T>, string | undefined> | undefined,
): T[] {
  return data === undefined ? [] : data.pages.flatMap((page) => [...page.items]);
}

function useCursorList<TParams, TItem>(
  key: string,
  params: TParams,
  fetcher: (
    client: ApiClient,
    params: TParams,
    cursor: string | undefined,
    signal: AbortSignal,
  ) => Promise<CursorPage<TItem>>,
  enabled: boolean,
): UseInfiniteQueryResult<InfiniteData<CursorPage<TItem>, string | undefined>, ApiError> {
  const client = useApiClient();
  return useInfiniteQuery<
    CursorPage<TItem>,
    ApiError,
    InfiniteData<CursorPage<TItem>, string | undefined>,
    unknown[],
    string | undefined
  >({
    queryKey: [key, params],
    initialPageParam: undefined,
    queryFn: ({ pageParam, signal }) => fetcher(client, params, pageParam, signal),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled,
  });
}

function pageQuery(extra: QueryParams, cursor: string | undefined): QueryParams {
  const query: QueryParams = { limit: PAGE_SIZE };
  for (const [key, value] of Object.entries(extra)) {
    if (value !== undefined && value !== "") query[key] = value;
  }
  if (cursor !== undefined) query["cursor"] = cursor;
  return query;
}

// -- Reads ---------------------------------------------------------------------------------------

export interface DomainParams {
  readonly domainId: string;
}

export interface PolicyParams extends DomainParams {
  readonly policyId: string;
  /** Omitted: the latest version. */
  readonly version?: number | undefined;
}

/** Latest version of each policy in the domain. */
export function usePolicies(
  domainId: string,
  enabled = true,
): UseInfiniteQueryResult<InfiniteData<CursorPage<PolicyView>, string | undefined>, ApiError> {
  return useCursorList<DomainParams, PolicyView>(
    GOVPOLICY_KEYS.policies,
    { domainId },
    (client, p, cursor, signal) =>
      client.get<PolicyList>(policiesPath(p.domainId), pageQuery({}, cursor), signal),
    enabled,
  );
}

/** One policy version. The view carries `etag`: keep it and send it as `If-Match` on save. */
export const usePolicy = createQueryHook<PolicyParams, PolicyView>({
  key: GOVPOLICY_KEYS.policy,
  fetcher: (client, p, signal) =>
    client.get<PolicyView>(
      policyPath(p.domainId, p.policyId),
      p.version === undefined ? undefined : { version: p.version },
      signal,
    ),
});

/** Every version of one policy, oldest first (not paginated by the server). */
export const usePolicyVersions = createQueryHook<PolicyParams, VersionList>({
  key: GOVPOLICY_KEYS.versions,
  fetcher: (client, p, signal) =>
    client.get<VersionList>(policyVersionsPath(p.domainId, p.policyId), undefined, signal),
});

export interface ViolationListParams extends DomainParams {
  readonly filters: ViolationFilters;
}

export function useViolations(
  domainId: string,
  filters: ViolationFilters = {},
  enabled = true,
): UseInfiniteQueryResult<InfiniteData<CursorPage<ViolationView>, string | undefined>, ApiError> {
  return useCursorList<ViolationListParams, ViolationView>(
    GOVPOLICY_KEYS.violations,
    { domainId, filters },
    (client, p, cursor, signal) =>
      client.get<ViolationList>(
        violationsPath(p.domainId),
        pageQuery(
          {
            status: p.filters.status,
            severity: p.filters.severity,
            policy_id: p.filters.policyId,
            rule_id: p.filters.ruleId,
          },
          cursor,
        ),
        signal,
      ),
    enabled,
  );
}

export interface ViolationParams extends DomainParams {
  readonly violationId: string;
}

export const useViolation = createQueryHook<ViolationParams, ViolationView>({
  key: GOVPOLICY_KEYS.violation,
  fetcher: (client, p, signal) =>
    client.get<ViolationView>(violationPath(p.domainId, p.violationId), undefined, signal),
});

export interface ExceptionListParams extends DomainParams {
  readonly filters: ExceptionFilters;
}

export function useExceptions(
  domainId: string,
  filters: ExceptionFilters = {},
  enabled = true,
): UseInfiniteQueryResult<InfiniteData<CursorPage<ExceptionView>, string | undefined>, ApiError> {
  return useCursorList<ExceptionListParams, ExceptionView>(
    GOVPOLICY_KEYS.exceptions,
    { domainId, filters },
    (client, p, cursor, signal) =>
      client.get<ExceptionList>(
        exceptionsPath(p.domainId),
        pageQuery(
          {
            status: p.filters.status,
            policy_id: p.filters.policyId,
            violation_id: p.filters.violationId,
          },
          cursor,
        ),
        signal,
      ),
    enabled,
  );
}

export interface BindingParams extends DomainParams {
  readonly policyId?: string | undefined;
  readonly point?: EnforcementPoint | undefined;
}

/** Every binding in the domain (the server does not paginate this list). */
export const useBindings = createQueryHook<BindingParams, BindingList>({
  key: GOVPOLICY_KEYS.bindings,
  fetcher: (client, p, signal) => {
    const query: QueryParams = {};
    if (p.policyId !== undefined) query["policy_id"] = p.policyId;
    if (p.point !== undefined) query["point"] = p.point;
    return client.get<BindingList>(bindingsPath(p.domainId), query, signal);
  },
});

/** Rule kind availability, latest run per domain and the point capability table. */
export const useGovernanceStatus = createQueryHook<Record<string, never>, GovernanceStatusView>({
  key: GOVPOLICY_KEYS.status,
  fetcher: (client, _p, signal) =>
    client.get<GovernanceStatusView>(statusPath(), undefined, signal),
});

// -- Mutations -----------------------------------------------------------------------------------

export interface CreatePolicyVars {
  readonly domainId: string;
  readonly body: PolicyCreateBody;
}

export interface SaveDraftVars {
  readonly domainId: string;
  readonly policyId: string;
  readonly body: PolicyDraftBody;
  /** The `etag` of the `PolicyView` the editor loaded, verbatim. Never overwritten on a 409. */
  readonly etag: string;
}

export interface StageVars {
  readonly domainId: string;
  readonly policyId: string;
  readonly body: PolicyStageBody;
}

export interface ExceptionRequestVars {
  readonly domainId: string;
  readonly violationId: string;
  readonly body: ExceptionRequestBody;
}

function useInvalidating<TVars, TData>(
  mutate: (client: ApiClient, vars: TVars) => Promise<TData>,
  keys: readonly string[],
): UseMutationResult<TData, ApiError, TVars> {
  const client = useApiClient();
  const queryClient = useQueryClient();
  return useMutation<TData, ApiError, TVars>({
    mutationFn: (vars) => mutate(client, vars),
    onSuccess: async () => {
      await Promise.all(keys.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
}

const POLICY_KEYS = [
  GOVPOLICY_KEYS.policies,
  GOVPOLICY_KEYS.policy,
  GOVPOLICY_KEYS.versions,
  GOVPOLICY_KEYS.bindings,
  GOVPOLICY_KEYS.status,
] as const;

/** `POST .../policies`: a new policy (version 1) or the next draft of an existing one. */
export function useCreatePolicy(): UseMutationResult<PolicyView, ApiError, CreatePolicyVars> {
  return useInvalidating<CreatePolicyVars, PolicyView>(
    (client, v) => client.post<PolicyView>(policiesPath(v.domainId), v.body),
    POLICY_KEYS,
  );
}

/** `PUT .../draft` with `If-Match`. A 409 `stale_version` is surfaced, never retried. */
export function useSaveDraft(): UseMutationResult<PolicyView, ApiError, SaveDraftVars> {
  return useInvalidating<SaveDraftVars, PolicyView>(
    (client, v) => client.put<PolicyView>(policyDraftPath(v.domainId, v.policyId), v.body, v.etag),
    POLICY_KEYS,
  );
}

/** Drafts a `governance_policy_publish` intent. The policy stays `draft` until the server says. */
export function usePublishPolicy(): UseMutationResult<ActionView, ApiError, StageVars> {
  return useInvalidating<StageVars, ActionView>(
    (client, v) => client.post<ActionView>(policyPublishPath(v.domainId, v.policyId), v.body),
    POLICY_KEYS,
  );
}

/** Drafts the retire intent (same action kind, retired status in the diff). */
export function useRetirePolicy(): UseMutationResult<ActionView, ApiError, StageVars> {
  return useInvalidating<StageVars, ActionView>(
    (client, v) => client.post<ActionView>(policyRetirePath(v.domainId, v.policyId), v.body),
    POLICY_KEYS,
  );
}

/** Opens a HITL `policy_exception` review item; a reviewer decides in the review queue. */
export function useRequestException(): UseMutationResult<
  ExceptionRequestView,
  ApiError,
  ExceptionRequestVars
> {
  return useInvalidating<ExceptionRequestVars, ExceptionRequestView>(
    (client, v) =>
      client.post<ExceptionRequestView>(exceptionRequestsPath(v.domainId, v.violationId), v.body),
    [GOVPOLICY_KEYS.violations, GOVPOLICY_KEYS.violation, GOVPOLICY_KEYS.exceptions],
  );
}
