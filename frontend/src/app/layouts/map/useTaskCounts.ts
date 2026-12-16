import { useQuery } from "@tanstack/react-query";
import { useApiClient } from "../../../api/index.js";
import { useAwaitingTile, useReviewTile, type PagedList } from "../../../features/overview/data";
import { SOURCE_STATUS_KEY } from "../../../features/source-status/hooks";
import { SOURCE_STATUS_PATH } from "../../../features/source-status/strings";
import type {
  SourceStatusEntry,
  SourceStatusResponse,
} from "../../../features/source-status/types";
import type { MapTaskKey } from "./tasks";

/** A count shown on a task, with the words a screen reader hears instead of the bare figure. */
export interface TaskCount {
  readonly text: string;
  readonly words: string;
}

export type TaskCounts = Readonly<Partial<Record<MapTaskKey, TaskCount>>>;

/**
 * Pure: how many items wait across the lists that loaded. A list that failed or is still loading
 * is left out (`undefined`), never counted as 0; when none loaded, or nothing waits, there is no
 * count at all. A list with a next page makes the total "N+".
 */
export function waitingCount(lists: readonly (PagedList<unknown> | undefined)[]): TaskCount | null {
  const known = lists.filter((list): list is PagedList<unknown> => list !== undefined);
  if (known.length === 0) return null;
  const total = known.reduce((sum, list) => sum + list.items.length, 0);
  if (total === 0) return null;
  const more = known.some((list) => list.next_cursor !== null && list.next_cursor !== undefined);
  const text = more ? `${total.toString()}+` : total.toString();
  return { text, words: `${text} waiting` };
}

/**
 * Pure: how many sources need a person (failing, or not connected yet), among the ones this
 * release can connect. `undefined` sources (loading, or the read failed) give no count.
 */
export function sourcesNeedingAction(
  sources: readonly SourceStatusEntry[] | undefined,
): TaskCount | null {
  if (sources === undefined) return null;
  const n = sources.filter(
    (entry) => entry.available && (entry.state === "failing" || entry.state === "not_connected"),
  ).length;
  if (n === 0) return null;
  return { text: n.toString(), words: `${n.toString()} ${n === 1 ? "needs" : "need"} attention` };
}

/**
 * The counts of the Map task rail. They compose reads that already exist (the same query keys as
 * the overview tiles and `useAttentionItems`, so each request is made once): the review queue,
 * the two action queues, and the source status. A read is issued only for a task the rail shows
 * (`visibleTasks`, resolved from the navigation model), so a user who cannot see a task never
 * triggers its reads. Domain reads also wait until a domain is selected. A read that fails or is
 * forbidden gives no count.
 */
export function useTaskCounts(domainId: string, visibleTasks: readonly MapTaskKey[]): TaskCounts {
  const client = useApiClient();
  const reviewVisible = visibleTasks.includes("review");
  const sourcesVisible = visibleTasks.includes("sources");
  const enabled = domainId !== "" && reviewVisible;
  const review = useReviewTile({ domainId }, enabled);
  const approval = useAwaitingTile({ domainId, state: "awaiting_approval" }, enabled);
  const confirmation = useAwaitingTile({ domainId, state: "awaiting_confirmation" }, enabled);
  const status = useQuery<SourceStatusResponse>({
    queryKey: [SOURCE_STATUS_KEY],
    queryFn: ({ signal }) =>
      client.get<SourceStatusResponse>(SOURCE_STATUS_PATH, undefined, signal),
    staleTime: 60_000,
    enabled: sourcesVisible,
  });
  const body: Partial<SourceStatusResponse> | undefined = status.data;
  const sources: readonly SourceStatusEntry[] | undefined = Array.isArray(body?.sources)
    ? body.sources
    : undefined;
  const out: Partial<Record<MapTaskKey, TaskCount>> = {};
  const waiting = reviewVisible
    ? waitingCount([review.data, approval.data, confirmation.data])
    : null;
  if (waiting !== null) out.review = waiting;
  const needing = sourcesVisible ? sourcesNeedingAction(sources) : null;
  if (needing !== null) out.sources = needing;
  return out;
}
