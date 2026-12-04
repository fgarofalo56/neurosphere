import { useAdminGet } from "../shared/transport";
import { quarantinePaths } from "./paths";
import type { QuarantinePage, QuarantineRecord } from "./types";

export const QUARANTINE_LIST_KEY = "admin-quarantine-list";
export const QUARANTINE_RECORD_KEY = "admin-quarantine-record";
export const QUARANTINE_PAGE_SIZE = 50;

export interface QuarantineFilters {
  readonly reason: string;
  readonly date: string;
}

/** One page of quarantine records (customer-level `config.manage`; the API decides). */
export function useQuarantineList(filters: QuarantineFilters, cursor: string | null) {
  return useAdminGet<QuarantinePage>(QUARANTINE_LIST_KEY, {
    path: quarantinePaths.list(),
    query: {
      limit: QUARANTINE_PAGE_SIZE,
      reason: filters.reason === "" ? undefined : filters.reason,
      date: filters.date === "" ? undefined : filters.date,
      cursor: cursor ?? undefined,
    },
  });
}

/** One record, read when the user opens its detail. */
export function useQuarantineRecord(docId: string | null) {
  return useAdminGet<QuarantineRecord>(
    QUARANTINE_RECORD_KEY,
    { path: quarantinePaths.record(docId ?? "") },
    docId !== null,
  );
}
