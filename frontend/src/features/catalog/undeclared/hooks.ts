import { createQueryHook } from "../../../api/index.js";
import type { CompletenessResponse, UndeclaredAgentsResponse } from "./types";

export const UNDECLARED_PATH = "/api/v1/catalog/undeclared-agents";
export const COMPLETENESS_PATH = "/api/v1/catalog/completeness";

/** The server derives scope from the caller; no domain parameter is sent. */
export const useUndeclaredAgents = createQueryHook<Record<string, never>, UndeclaredAgentsResponse>(
  {
    key: "catalog-undeclared-agents",
    fetcher: (client, _p, signal) =>
      client.get<UndeclaredAgentsResponse>(UNDECLARED_PATH, undefined, signal),
  },
);

export const useCompleteness = createQueryHook<Record<string, never>, CompletenessResponse>({
  key: "catalog-completeness",
  fetcher: (client, _p, signal) =>
    client.get<CompletenessResponse>(COMPLETENESS_PATH, undefined, signal),
});
