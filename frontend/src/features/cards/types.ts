/** Wire types of the card and safety-record routes (PRP-131). Unknown is `null`, never 0. */

export type SourceKind =
  "catalog" | "evaluation" | "safety_evaluation" | "policy" | "risk" | "not_recorded";

export interface CardField {
  readonly field_id: string;
  readonly value: string | null;
  readonly source_kind: SourceKind;
  readonly source_ref: string | null;
}

export type Method =
  "red_team_manual" | "red_team_automated" | "benchmark" | "content_safety_eval" | "other";

export interface FindingCounts {
  readonly critical: number | null;
  readonly high: number | null;
  readonly medium: number | null;
  readonly low: number | null;
  readonly info: number | null;
}

export interface SafetyRecord {
  readonly record_id: string;
  readonly subject_id: string;
  readonly method: Method;
  readonly origin: "imported" | "internal";
  readonly tool_ref: string | null;
  readonly attack_categories: readonly string[];
  readonly performed_at: string;
  readonly performed_by: string | null;
  readonly findings_by_severity: FindingCounts;
  readonly passed: boolean | null;
  readonly evidence_refs: readonly string[];
  readonly imported_artifact_sha256: string | null;
  readonly dataset: { readonly dataset_id: string; readonly dataset_version: string } | null;
  readonly recorded_by: string;
  readonly recorded_at: string;
}

export interface CardView {
  readonly card_id: string;
  readonly card_kind: "agent_card" | "model_card";
  readonly subject_id: string;
  readonly generated_at: string;
  readonly fields: readonly CardField[];
  readonly export_sha256: string;
  readonly scope_note: string | null;
  readonly template_version: string;
  readonly disclaimer: string;
  readonly labels: Readonly<Record<string, string>>;
  readonly customer_authored: readonly string[];
  readonly safety_records: readonly SafetyRecord[];
  readonly safety_truncated: boolean;
}

export interface RecordList {
  readonly available: boolean;
  readonly unavailable_reason: string | null;
  readonly items: readonly SafetyRecord[];
  readonly truncated: boolean;
}

export interface RecordBody {
  readonly idempotency_key: string;
  readonly method: Method;
  readonly performed_at: string;
  readonly attack_categories: readonly string[];
  readonly tool_ref: string | null;
  readonly findings: Partial<Record<keyof FindingCounts, number>>;
  readonly passed: boolean | null;
  readonly evidence_refs: readonly string[];
  readonly dataset: { readonly dataset_id: string; readonly dataset_version: string } | null;
  readonly imported_artifact_sha256: string | null;
}
