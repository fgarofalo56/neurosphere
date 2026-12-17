import type { ActionView } from "../../actions/types";
import type { EnforcementBinding, PointCapabilityView } from "../policy/types";

/**
 * Views of the gateway enforcement API
 * (`services/api/neurosphere_api/governance/enforcement/gateway/models.py`). Metadata only.
 */
export type { ActionView, EnforcementBinding, PointCapabilityView };

export interface GatewayChoice {
  readonly gateway_id: string;
  readonly name: string;
  readonly cloud: "commercial" | "government";
  readonly mode: "observe" | "manage";
}

export interface EnforcementBindingView {
  readonly binding: EnforcementBinding;
  readonly etag: string;
  readonly version: number;
  readonly retired: boolean;
  readonly capability: PointCapabilityView | null;
  /** The binding's own gateway, when its target names one. */
  readonly gateway_id: string | null;
  /** Gateways registered in the domain, for a binding without a target. */
  readonly gateways: readonly GatewayChoice[];
  /** Why nothing can be written ("gateway in observe mode", the Government message). */
  readonly advisory: string | null;
  /** How far the control is verified (the in-memory twin only; G17 is open). */
  readonly note: string | null;
}

export interface EnforcementBindingList {
  readonly items: readonly EnforcementBindingView[];
}

export interface BindingCheckView {
  readonly binding: EnforcementBindingView;
  readonly drifted: boolean;
  readonly reason: string | null;
}

export type Rollout = "canary" | "all";

export interface ApplyVars {
  readonly domainId: string;
  readonly bindingId: string;
  readonly rollout: Rollout;
  readonly gatewayId: string | null;
  readonly idempotencyKey: string;
}

export interface RemoveVars {
  readonly domainId: string;
  readonly bindingId: string;
  readonly gatewayId: string | null;
  readonly idempotencyKey: string;
}

export interface RecordVars {
  readonly domainId: string;
  readonly bindingId: string;
  readonly intentId: string;
}

export interface CheckVars {
  readonly domainId: string;
  readonly bindingId: string;
}
