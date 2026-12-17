import { useQuery } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiError } from "../../api/index.js";
import { sandboxStatusPath } from "./paths";
import type { SandboxSummary } from "./types";

const STATUS_KEY = "sandbox-status";
const NO_PARAMS: Record<string, never> = {};

export const useSandboxStatus = createQueryHook<Record<string, never>, SandboxSummary>({
  key: STATUS_KEY,
  fetcher: (client, _params, signal) =>
    client.get<SandboxSummary>(sandboxStatusPath(), undefined, signal),
});

/**
 * Whether this deployment has a sandbox at all. False only when the API has said so (200 with
 * `available: false`, as a hosted deployment answers). While the answer is loading, and when the
 * call fails or is forbidden, the sandbox counts as present: the shell then behaves as it always
 * did, and the API still decides every request.
 *
 * Shares the status page's cache entry. It never refetches on its own: a deployment does not
 * gain or lose its sandbox while a page is open.
 */
export function useSandboxAvailable(): boolean {
  const client = useApiClient();
  const query = useQuery<SandboxSummary, ApiError>({
    queryKey: [STATUS_KEY, NO_PARAMS],
    queryFn: ({ signal }) => client.get<SandboxSummary>(sandboxStatusPath(), undefined, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  return query.data?.available !== false;
}
