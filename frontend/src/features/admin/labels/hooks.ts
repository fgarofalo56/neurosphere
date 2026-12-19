import { useAdminGet } from "../shared/transport";
import { labelPaths } from "./paths";
import type { LabelStatus, MappingList, UnmappedList } from "./types";

export const LABEL_STATUS_KEY = "catalog-label-status";
export const LABEL_MAPPINGS_KEY = "catalog-label-mappings";
export const LABEL_UNMAPPED_KEY = "catalog-label-unmapped";

/** Coverage per label system for one domain (data.read; the API decides). */
export function useLabelStatus(domain: string) {
  return useAdminGet<LabelStatus>(
    LABEL_STATUS_KEY,
    { path: labelPaths.status(domain) },
    domain !== "",
  );
}

export function useLabelMappings(domain: string) {
  return useAdminGet<MappingList>(
    LABEL_MAPPINGS_KEY,
    { path: labelPaths.mappings(domain) },
    domain !== "",
  );
}

export function useUnmappedLabels(domain: string) {
  return useAdminGet<UnmappedList>(
    LABEL_UNMAPPED_KEY,
    { path: labelPaths.unmapped(domain) },
    domain !== "",
  );
}
