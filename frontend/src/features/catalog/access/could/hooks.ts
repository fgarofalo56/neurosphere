import { createMutationHook } from "../../../../api/index.js";
import { CATALOG_API_PREFIX } from "../../paths";
import type { CouldBody, CouldResponse } from "./types";

export function couldPath(): string {
  return `${CATALOG_API_PREFIX}/access/could`;
}

/** Asks who could use the selected data. Scope comes from the server identity only. */
export const useCouldAccess = createMutationHook<CouldBody, CouldResponse>({
  mutate: (client, body) => client.post<CouldResponse>(couldPath(), body),
});
