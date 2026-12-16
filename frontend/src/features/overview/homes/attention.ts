import { useQuery } from "@tanstack/react-query";
import { useApiClient } from "../../../api/index.js";
import { ACTIONS_PATH } from "../../actions/paths";
import { REVIEW_PATH } from "../../review/paths";
import { SOURCE_STATUS_KEY } from "../../source-status/hooks";
import { CONNECTORS_HREF, SOURCE_LABELS, SOURCE_STATUS_PATH } from "../../source-status/strings";
import type { SourceStatusEntry, SourceStatusResponse } from "../../source-status/types";
import { countText, useAwaitingTile, useReviewTile, type PagedList } from "../data";

/**
 * "Needs attention" and "Needs a decision" items for the layout homes (PRP-142). Composes reads
 * that already exist, with the same query keys, so a home that also shows the overview tiles makes
 * each request once. Every item is a LINK to the existing page that does the work (clarification
 * 7): no new write path. A read that failed or was forbidden is left out, never shown as zero, and
 * counted in `unavailable` so the home can say how many reads could not be loaded.
 *
 * Only the layout homes call this hook; the classic home (`OverviewPage`) never does, so the
 * classic request set is unchanged.
 */

export type AttentionKind =
  "review" | "awaiting_approval" | "awaiting_confirmation" | "source_failing";

export interface AttentionItem {
  /** Stable key for lists. */
  readonly id: string;
  readonly kind: AttentionKind;
  /** One sentence in product words. */
  readonly title: string;
  /** The one action: a link to the existing page. */
  readonly action: { readonly label: string; readonly to: string };
}

export interface AttentionResult {
  readonly items: readonly AttentionItem[];
  /** True while any read is still pending (no item is invented meanwhile). */
  readonly loading: boolean;
  /** How many of the composed reads failed or were forbidden. */
  readonly unavailable: number;
  /** How many reads the hook composes. */
  readonly reads: number;
}

/** State of one composed read, as the pure builder sees it. */
export type ReadState<T> =
  | { readonly status: "pending" }
  | { readonly status: "error" }
  | { readonly status: "success"; readonly data: T };

export interface AttentionReads {
  readonly review: ReadState<PagedList<unknown>>;
  readonly awaitingApproval: ReadState<PagedList<unknown>>;
  readonly awaitingConfirmation: ReadState<PagedList<unknown>>;
  readonly sources: ReadState<Partial<SourceStatusResponse>>;
}

function withDomain(path: string, domainId: string): string {
  return domainId === ""
    ? path
    : `${path}?${new URLSearchParams({ domain_id: domainId }).toString()}`;
}

function listItem(
  read: ReadState<PagedList<unknown>>,
  kind: AttentionKind,
  title: (count: string) => string,
  action: { label: string; to: string },
): AttentionItem | null {
  if (read.status !== "success" || read.data.items.length === 0) return null;
  return { id: kind, kind, title: title(countText(read.data)), action };
}

/** Pure: the attention items and the counts for one set of read states (exported for tests). */
export function buildAttention(reads: AttentionReads, domainId: string): AttentionResult {
  const all = [reads.review, reads.awaitingApproval, reads.awaitingConfirmation, reads.sources];
  const items: AttentionItem[] = [];
  const push = (item: AttentionItem | null): void => {
    if (item !== null) items.push(item);
  };
  push(
    listItem(
      reads.review,
      "review",
      (n) => `${n} ${n === "1" ? "item waits" : "items wait"} for review`,
      { label: "Open the review queue", to: withDomain(REVIEW_PATH, domainId) },
    ),
  );
  push(
    listItem(
      reads.awaitingApproval,
      "awaiting_approval",
      (n) => `${n} ${n === "1" ? "action waits" : "actions wait"} for approval`,
      { label: "Review actions", to: withDomain(ACTIONS_PATH, domainId) },
    ),
  );
  push(
    listItem(
      reads.awaitingConfirmation,
      "awaiting_confirmation",
      (n) => `${n} ${n === "1" ? "action waits" : "actions wait"} for confirmation`,
      { label: "Confirm actions", to: withDomain(ACTIONS_PATH, domainId) },
    ),
  );
  if (reads.sources.status === "success") {
    const body = reads.sources.data.sources;
    const list: readonly SourceStatusEntry[] = Array.isArray(body) ? body : [];
    for (const entry of list) {
      if (entry.state !== "failing") continue;
      items.push({
        id: `source_failing:${entry.source}`,
        kind: "source_failing",
        title: `${SOURCE_LABELS[entry.source]} is failing`,
        action: { label: "Open Connectors", to: CONNECTORS_HREF },
      });
    }
  }
  return {
    items,
    loading: all.some((r) => r.status === "pending"),
    unavailable: all.filter((r) => r.status === "error").length,
    reads: all.length,
  };
}

function stateOf<T>(query: {
  readonly isPending: boolean;
  readonly isError: boolean;
  readonly data: T | undefined;
  readonly failureCount?: number;
  readonly errorUpdateCount?: number;
}): ReadState<T> {
  if (query.isError) return { status: "error" };
  // An errored query with no data is refetched when a second observer mounts, and TanStack Query
  // v5 then reports "pending" and clears the error. A query that has already failed is still
  // unavailable, not pending: `errorUpdateCount` survives the refetch; `failureCount` covers a
  // failure inside the running fetch.
  if (
    query.data === undefined &&
    ((query.failureCount ?? 0) > 0 || (query.errorUpdateCount ?? 0) > 0)
  ) {
    return { status: "error" };
  }
  if (query.isPending || query.data === undefined) return { status: "pending" };
  return { status: "success", data: query.data };
}

/**
 * The attention items of the selected domain. Domain reads wait until `domainId` is known; the
 * source status read is the shared `GET /api/v1/sources/status` (same key as `useSourceStatus`).
 */
export function useAttentionItems(domainId: string): AttentionResult {
  const enabled = domainId !== "";
  const client = useApiClient();
  const review = useReviewTile({ domainId }, enabled);
  const approval = useAwaitingTile({ domainId, state: "awaiting_approval" }, enabled);
  const confirmation = useAwaitingTile({ domainId, state: "awaiting_confirmation" }, enabled);
  const sources = useQuery<SourceStatusResponse>({
    queryKey: [SOURCE_STATUS_KEY],
    queryFn: ({ signal }) =>
      client.get<SourceStatusResponse>(SOURCE_STATUS_PATH, undefined, signal),
    staleTime: 60_000,
  });
  return buildAttention(
    {
      review: stateOf<PagedList<unknown>>(review),
      awaitingApproval: stateOf<PagedList<unknown>>(approval),
      awaitingConfirmation: stateOf<PagedList<unknown>>(confirmation),
      sources: stateOf<Partial<SourceStatusResponse>>(sources),
    },
    domainId,
  );
}
