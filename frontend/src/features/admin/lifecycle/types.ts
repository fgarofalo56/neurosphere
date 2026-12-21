/** Response shapes of the lifecycle and residency routes (services/api/openapi.json, PRP-83). */

export type WorkerMode = "dry_run" | "execute";

export interface LifecycleStatus {
  readonly mode: WorkerMode;
  readonly policy_status: "set" | "unset";
  readonly policy_problem: string | null;
  readonly policy_version: string | null;
  readonly queue_depth: number;
  readonly active_holds: number;
}

export interface HoldView {
  readonly hold_id: string;
  readonly reason_code: string;
  readonly target_kind: string | null;
  readonly record_id: string | null;
  /** First 12 hex characters of the SHA-256 of the held subject id; the id is never returned. */
  readonly subject_ref: string | null;
  readonly data_class: string | null;
  readonly custodians: readonly string[];
  readonly placed_at: string;
}

export type ActionKind = "expire" | "delete" | "pseudonymize" | "erase_subject";
export type RequestState = "pending" | "queued" | "done";
export type Effect = "none" | "deleted" | "pseudonymized" | "mapping_destroyed" | "exported";

export interface Outcome {
  readonly request_id: string;
  readonly action: ActionKind;
  readonly status: "completed" | "queued" | "refused" | "failed" | "not_due";
  readonly reason: string;
  /** Rule number, 1 (audit immutability) to 5 (maximum retention), or null. */
  readonly governing_rule: number | null;
  readonly blocked_by: number | null;
  readonly effect: Effect;
  readonly verified: boolean;
  readonly dry_run: boolean;
}

export interface RequestView {
  readonly request_id: string;
  readonly action: ActionKind;
  readonly state: RequestState;
  readonly dry_run: boolean;
  readonly requested_by: string;
  readonly submitted_at: string;
  readonly updated_at: string | null;
  /** First 12 hex characters of the SHA-256 of the subject id, or null for a target request. */
  readonly subject_ref: string | null;
  /** `<target kind> in <container>`, or null for a subject request. */
  readonly target_summary: string | null;
  readonly outcome: Outcome | null;
}

export interface RequestAccepted {
  readonly request_id: string;
  readonly state: RequestState;
  readonly deduplicated: boolean;
}

export type WithinPolicy = "true" | "false" | "unknown";

export interface ResidencyReport {
  readonly policy: "enforced" | "unset";
  readonly approved_regions: readonly string[];
  readonly invalid_entries: number;
  readonly domains: readonly {
    readonly domain_id: string;
    readonly residency_region: string;
    readonly within_policy: WithinPolicy;
  }[];
  readonly content_store: {
    readonly storage_account: string;
    readonly region: string | null;
    readonly within_policy: WithinPolicy;
  } | null;
}

export interface PlaceHoldVars {
  readonly reasonCode: string;
  readonly targetKind: string;
  readonly recordId: string;
  readonly subjectId: string;
  readonly dataClass: string;
}

export interface SubmitRequestVars {
  readonly action: ActionKind;
  readonly targetKind: string;
  readonly container: string;
  readonly recordId: string;
  readonly subjectId: string;
  readonly dryRun: boolean;
}
