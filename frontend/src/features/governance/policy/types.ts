import type {
  EnforcementBinding,
  PolicyDefinition,
  PolicyException,
  PolicyViolation,
} from "@neurosphere/contracts";
import type { ActionView } from "../../actions/types";

/**
 * Views of the governance policy API (`services/api/neurosphere_api/governance/policy/models.py`).
 * The engine documents are the PRP-99 contract types; the server wraps each with its ETag.
 * Metadata only: no view carries interaction content.
 */
export type { ActionView, EnforcementBinding, PolicyDefinition, PolicyException, PolicyViolation };

export type PolicyRule = PolicyDefinition["rules"][number];
/** Open-ended on the wire: PRP-110 adds `identity_entitlement`; readers tolerate unknown kinds. */
// identity_entitlement is a contract kind with no editor form yet: PRP-119 adds the form and
// removes the exclusion.
export type KnownRuleKind = Exclude<PolicyRule["kind"], "identity_entitlement">;
export type PolicyStatus = PolicyDefinition["status"];
export type PolicySeverity = PolicyDefinition["severity"];
export type EnforcementMode = NonNullable<PolicyDefinition["mode"]>;
export type EnforcementPoint = EnforcementBinding["point"];
export type BindingState = EnforcementBinding["state"];
export type ViolationStatus = PolicyViolation["status"];
export type ExceptionStatus = PolicyException["status"];
export type EvidenceItem = PolicyViolation["evidence"][number];

export const KNOWN_RULE_KINDS: readonly KnownRuleKind[] = [
  "model_allow_list",
  "data_sensitivity_access",
  "residency",
  "budget",
  "required_owner",
  "required_attestation",
  "required_approval",
  "content_rule",
  "registration_required",
];

/** True when this UI version has an editor form for the kind. */
export function isKnownRuleKind(kind: string): kind is KnownRuleKind {
  return (KNOWN_RULE_KINDS as readonly string[]).includes(kind);
}

export interface PublishRefusalView {
  readonly reason: string;
  readonly pointer: string;
}

/** One policy version. `etag` is sent verbatim as `If-Match` on `PUT .../draft`. */
export interface PolicyView {
  readonly policy: PolicyDefinition;
  readonly etag: string;
  readonly policy_digest: string;
  readonly publish_refusals: readonly PublishRefusalView[];
}

export interface PolicyList {
  readonly items: readonly PolicyView[];
  readonly next_cursor: string | null;
}

export interface VersionList {
  readonly items: readonly PolicyView[];
}

export interface ViolationView {
  readonly violation: PolicyViolation;
  readonly etag: string;
}

export interface ViolationList {
  readonly items: readonly ViolationView[];
  readonly next_cursor: string | null;
}

export interface ExceptionView {
  readonly exception: PolicyException;
  readonly etag: string;
}

export interface ExceptionList {
  readonly items: readonly ExceptionView[];
  readonly next_cursor: string | null;
}

/** The requested exception and the HITL `policy_exception` review item it opened. */
export interface ExceptionRequestView {
  readonly exception: PolicyException;
  readonly etag: string;
  readonly review_item_id: string;
}

export interface PointCapabilityView {
  readonly point: string;
  readonly can_block: boolean;
  readonly what_it_blocks: string;
  readonly owning_prp: string;
}

export interface BindingView {
  readonly binding: EnforcementBinding;
  readonly etag: string;
  readonly version: number;
  readonly retired: boolean;
  readonly capability: PointCapabilityView | null;
}

export interface BindingList {
  readonly items: readonly BindingView[];
}

export interface RuleKindStatusView {
  readonly kind: string;
  readonly status: "available" | "evaluator_unavailable";
  readonly reason: string | null;
}

export interface RunStatusView {
  readonly domain_id: string;
  /** Null: no evaluation run yet. */
  readonly status: Readonly<Record<string, unknown>> | null;
}

export interface GovernanceStatusView {
  readonly rule_kinds: readonly RuleKindStatusView[];
  readonly runs: readonly RunStatusView[];
  readonly runs_truncated: boolean;
  readonly points: readonly PointCapabilityView[];
}

// -- Request bodies (extra fields are refused by the server) -------------------------------------

export interface PolicyDraftBody {
  readonly display_name: string;
  readonly document_url?: string | null;
  readonly mode: EnforcementMode;
  readonly severity: PolicySeverity;
  readonly rules: readonly PolicyRule[];
}

export interface PolicyCreateBody extends PolicyDraftBody {
  readonly policy_id: string;
}

/** Publish or retire: the exact version the maker confirms. Target and diff are server-built. */
export interface PolicyStageBody {
  readonly version: number;
  /** 16 to 128 characters of `[A-Za-z0-9._:-]`; one per attempt so a retry replays. */
  readonly idempotency_key: string;
  readonly channel?: "button" | "chat" | "rest" | "mcp";
}

export interface ExceptionRequestBody {
  readonly justification_code: string;
  /** 1 to 1000 characters; the server keeps only its SHA-256. */
  readonly justification_text: string;
  /** RFC 3339 UTC; in the future and within the server maximum. */
  readonly expires_at: string;
}

// -- Query filters -------------------------------------------------------------------------------

export interface ViolationFilters {
  readonly status?: ViolationStatus | undefined;
  readonly severity?: PolicySeverity | undefined;
  readonly policyId?: string | undefined;
  readonly ruleId?: string | undefined;
}

export interface ExceptionFilters {
  readonly status?: ExceptionStatus | undefined;
  readonly policyId?: string | undefined;
  readonly violationId?: string | undefined;
}
