import {
  useInfiniteQuery,
  type InfiniteData,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiError } from "../../../api/index.js";

export const VERSIONS_PATH = "/api/v1/catalog/versions";
export const VERSIONS_DIFF_PATH = "/api/v1/catalog/versions/diff";
export const HISTORY_PAGE_SIZE = 25;

/** Mirrors services/api/neurosphere_api/catalog/revisions/models.py. */
export interface RevisionRecord {
  readonly revision_id: string;
  readonly entity_id: string;
  readonly entity_type: string;
  readonly entity_version: number;
  readonly previous_version?: number | null;
  readonly operation: string;
  readonly recorded_at: string;
  readonly recorded_by?: string | null;
  readonly changed_fields: readonly string[];
  readonly change_reason?: string | null;
}

export interface RevisionItem {
  readonly revision: RevisionRecord;
  readonly reconstructed: boolean;
}

export interface RevisionPage {
  readonly items: readonly RevisionItem[];
  readonly next_cursor: string | null;
  readonly gaps: readonly number[];
}

/** Contract EntityRevisionDiff (packages/contracts catalog/v1/entity_revision_diff). */
export interface RevisionChange {
  readonly path: string;
  readonly op: "added" | "removed" | "changed";
  readonly before?: unknown;
  readonly after?: unknown;
}

export interface RevisionDiffView {
  readonly entity_id: string;
  readonly from_version: number;
  readonly to_version: number;
  readonly changes: readonly RevisionChange[];
  readonly capability_changes: {
    readonly added: readonly string[];
    readonly removed: readonly string[];
  };
  readonly tag_changes: {
    readonly added: readonly string[];
    readonly removed: readonly string[];
  };
  readonly truncated: boolean;
}

/** Cursor-paged revisions, newest first. */
export function useRevisions(
  entityId: string,
): UseInfiniteQueryResult<InfiniteData<RevisionPage, string | undefined>, ApiError> {
  const client = useApiClient();
  return useInfiniteQuery<
    RevisionPage,
    ApiError,
    InfiniteData<RevisionPage, string | undefined>,
    unknown[],
    string | undefined
  >({
    queryKey: ["catalog-revisions", entityId],
    initialPageParam: undefined,
    queryFn: ({ pageParam, signal }) =>
      client.get<RevisionPage>(
        VERSIONS_PATH,
        { entity_id: entityId, limit: HISTORY_PAGE_SIZE, cursor: pageParam },
        signal,
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export interface DiffParams {
  readonly entityId: string;
  readonly from: number;
  readonly to: number;
}

export const useRevisionDiff = createQueryHook<DiffParams, RevisionDiffView>({
  key: "catalog-revision-diff",
  fetcher: (client, p, signal) =>
    client.get<RevisionDiffView>(
      VERSIONS_DIFF_PATH,
      { entity_id: p.entityId, from: p.from, to: p.to },
      signal,
    ),
});

/**
 * The revision store answers 503 `revisions_unconfigured` when it is switched off. The shared
 * client maps every 5xx to dependency_transient, so the reason is read from the problem body.
 */
export function isRevisionsUnavailable(error: ApiError | null): boolean {
  if (error === null) return false;
  const problem = error.problem as { reason?: unknown; code?: unknown } | undefined;
  return problem?.reason === "revisions_unconfigured" || problem?.code === "revisions_unconfigured";
}
