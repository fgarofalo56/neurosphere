import type { EnforcementBinding, PointCapabilityView } from "../../policy/types";

/**
 * Views of the tool-call guard API
 * (`services/api/neurosphere_api/governance/enforcement/tools/models.py`). Metadata only: no
 * tool argument is ever in a response.
 */
export type GuardPoint = "tool_call" | "mcp_server" | "mcp_client";
export type GuardState = "active" | "disabled";

export interface EffectCounts {
  readonly allow: number;
  readonly audit: number;
  readonly deny: number;
}

export interface ToolBindingView {
  readonly binding: EnforcementBinding;
  readonly etag: string;
  readonly version: number;
  readonly retired: boolean;
  readonly capability: PointCapabilityView | null;
  readonly statement: string;
  readonly last_24h: EffectCounts;
}

export interface ToolBindingList {
  readonly guard_state: GuardState;
  readonly statement: string;
  readonly items: readonly ToolBindingView[];
}
