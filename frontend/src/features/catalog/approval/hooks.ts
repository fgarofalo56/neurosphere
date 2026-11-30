import { createMutationHook, createQueryHook } from "../../../api/index.js";
import type { ActionView } from "../../actions/types";

/** Wire model from catalog/approval/models.py; checks use the generated action contract. */
export interface ApprovalStatus {
  entity_id: string;
  approval: { state?: string; intent_id?: string | null; audit_id?: string | null };
  open_intent: ActionView | null;
  mode: string;
  prerequisite_results: ActionView["intent"]["prerequisite_results"];
  effect: "neurosphere_state";
}
export interface ApprovalParams {
  domainId: string;
  entityId: string;
}
export interface ApprovalVars extends ApprovalParams {
  operation: "submit" | "suspend";
  idempotencyKey: string;
  reasonCode?: string;
  evidence?: readonly string[];
}
export function approvalPath(p: ApprovalParams): string {
  return `/api/v1/catalog/approvals/domains/${encodeURIComponent(p.domainId)}/agent-versions/${encodeURIComponent(p.entityId)}`;
}
export const useApprovalStatus = createQueryHook<ApprovalParams, ApprovalStatus>({
  key: "catalog-approval-status",
  fetcher: (client, p, signal) => client.get<ApprovalStatus>(approvalPath(p), undefined, signal),
});
export const useDraftApproval = createMutationHook<ApprovalVars, ActionView>({
  mutate: (client, v) =>
    client.post<ActionView>(`${approvalPath(v)}/${v.operation}`, {
      idempotency_key: v.idempotencyKey,
      channel: "button",
      ...(v.operation === "suspend"
        ? { reason_code: v.reasonCode, evidence: v.evidence ?? [] }
        : {}),
    }),
});
