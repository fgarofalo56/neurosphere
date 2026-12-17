import { createMutationHook, createQueryHook } from "../../../api/index.js";
import { enforcementBindingPath, enforcementBindingsPath } from "./paths";
import type {
  ActionView,
  ApplyVars,
  BindingCheckView,
  CheckVars,
  EnforcementBindingList,
  EnforcementBindingView,
  RecordVars,
  RemoveVars,
} from "./types";

/** The gateway bindings of one domain (the API checks `govpolicy.read` there). */
export const useEnforcementBindings = createQueryHook<{ domainId: string }, EnforcementBindingList>(
  {
    key: "governance-enforcement-bindings",
    fetcher: (client, p, signal) =>
      client.get<EnforcementBindingList>(
        enforcementBindingsPath(p.domainId),
        { point: "gateway" },
        signal,
      ),
  },
);

/**
 * Drafts a `gateway_policy_apply` intent. Nothing changes on the gateway here: the intent goes
 * through validate, confirmation, approval and the executor like every other action.
 */
export const useDraftApply = createMutationHook<ApplyVars, ActionView>({
  mutate: (client, v) =>
    client.post<ActionView>(enforcementBindingPath(v.domainId, v.bindingId, "apply"), {
      rollout: v.rollout,
      ...(v.gatewayId === null ? {} : { gateway_id: v.gatewayId }),
      idempotency_key: v.idempotencyKey,
      channel: "button",
    }),
});

export const useDraftRemove = createMutationHook<RemoveVars, ActionView>({
  mutate: (client, v) =>
    client.post<ActionView>(enforcementBindingPath(v.domainId, v.bindingId, "remove"), {
      ...(v.gatewayId === null ? {} : { gateway_id: v.gatewayId }),
      idempotency_key: v.idempotencyKey,
      channel: "button",
    }),
});

/** Records an executed and verified apply or remove on the binding (`govpolicy.manage`). */
export const useRecordResult = createMutationHook<RecordVars, EnforcementBindingView>({
  mutate: (client, v) =>
    client.post<EnforcementBindingView>(enforcementBindingPath(v.domainId, v.bindingId, "record"), {
      intent_id: v.intentId,
    }),
});

/** Dry-runs the last recorded apply against the gateway; never writes to it. */
export const useCheckBinding = createMutationHook<CheckVars, BindingCheckView>({
  mutate: (client, v) =>
    client.post<BindingCheckView>(enforcementBindingPath(v.domainId, v.bindingId, "check"), {}),
});
