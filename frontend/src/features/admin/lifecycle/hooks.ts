import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import type { ApiError } from "../../../api/index.js";
import {
  adminDownload,
  useAdminGet,
  useAdminTransport,
  useEtagMutation,
} from "../shared/transport";
import { lifecyclePaths } from "./paths";
import type {
  HoldView,
  LifecycleStatus,
  PlaceHoldVars,
  RequestAccepted,
  RequestView,
  ResidencyReport,
  SubmitRequestVars,
} from "./types";

export const STATUS_KEY = "lifecycle-status";
export const HOLDS_KEY = "lifecycle-holds";
export const REQUESTS_KEY = "lifecycle-requests";
export const RESIDENCY_KEY = "lifecycle-residency";

export function useLifecycleStatus() {
  return useAdminGet<LifecycleStatus>(STATUS_KEY, { path: lifecyclePaths.status() });
}

export function useHolds() {
  return useAdminGet<readonly HoldView[]>(HOLDS_KEY, { path: lifecyclePaths.holds() });
}

export function useRequests() {
  return useAdminGet<readonly RequestView[]>(REQUESTS_KEY, {
    path: lifecyclePaths.requests(),
    query: { limit: 50 },
  });
}

export function useResidency() {
  return useAdminGet<ResidencyReport>(RESIDENCY_KEY, { path: lifecyclePaths.residency() });
}

/** Invalidates every lifecycle read after a write (the list is the verified read-back). */
export function useInvalidateLifecycle(): () => Promise<void> {
  const client = useQueryClient();
  return useCallback(async () => {
    await Promise.all(
      [STATUS_KEY, HOLDS_KEY, REQUESTS_KEY].map((key) =>
        client.invalidateQueries({ queryKey: [key] }),
      ),
    );
  }, [client]);
}

export function usePlaceHold() {
  return useEtagMutation<PlaceHoldVars, HoldView>((v) => ({
    method: "POST",
    path: lifecyclePaths.holds(),
    body: {
      reason_code: v.reasonCode,
      ...(v.targetKind === "" ? {} : { target_kind: v.targetKind }),
      ...(v.recordId === "" ? {} : { record_id: v.recordId }),
      ...(v.subjectId === "" ? {} : { subject_id: v.subjectId }),
      ...(v.dataClass === "" ? {} : { data_class: v.dataClass }),
    },
  }));
}

/** DELETE answers 204 with no body, so it goes through the download seam (no JSON expected). */
export function useReleaseHold() {
  const transport = useAdminTransport();
  return useMutation<unknown, ApiError, string>({
    mutationFn: (holdId) =>
      adminDownload(transport, { method: "DELETE", path: lifecyclePaths.hold(holdId) }, "released"),
  });
}

export function useSubmitRequest() {
  return useEtagMutation<SubmitRequestVars, RequestAccepted>((v) => ({
    method: "POST",
    path: lifecyclePaths.requests(),
    body: {
      action: v.action,
      dry_run: v.dryRun,
      ...(v.action === "erase_subject"
        ? { subject_id: v.subjectId }
        : {
            target: { target_kind: v.targetKind, container: v.container, record_id: v.recordId },
          }),
    },
  }));
}
