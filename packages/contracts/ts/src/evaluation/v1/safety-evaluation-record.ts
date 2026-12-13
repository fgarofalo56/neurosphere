/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Finding count of 0 or more, or null when not reported (never 0 for unknown).
 *
 * This interface was referenced by `SafetyEvaluationRecord`'s JSON-Schema
 * via the `definition` "finding_count".
 */
export type SafetyFindingCount = number | null;

/**
 * A recorded safety or red-team evaluation of one agent version or model deployment (PRP-110; written by PRP-131). NeuroSphere records that a named method was run on a date and how many findings of each severity the tool reported; it does not run attacks, grade them or state that anything is safe. Unknown is null, never 0: a severity count the tool did not report is null and passed is null unless the tool reported it. Evidence is by reference only (pointers and an artifact digest): the record has no field for an attack prompt, a model output or free-text findings.
 */
export interface SafetyEvaluationRecord {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase identifier of this record, unique per customer.
   */
  record_id: string;
  /**
   * Sovereign cloud boundary. Government data is never bridged to Commercial.
   */
  cloud: "commercial" | "government";
  /**
   * Customer segment of the canonical ID grammar.
   */
  customer_id: string;
  /**
   * Owning domain; authorization scope anchor. Canonical ID (canonical_id.schema.json) whose type segment is 'domain'.
   */
  domain_id: string;
  /**
   * Canonical id of the evaluated agent version or model deployment.
   */
  subject_id: string;
  /**
   * How the evaluation was performed. Open-ended: readers must tolerate unknown values.
   */
  method: "red_team_manual" | "red_team_automated" | "benchmark" | "content_safety_eval" | "other";
  /**
   * imported = supplied by a tool the customer ran; internal = derived from a NeuroSphere evaluation result.
   */
  origin: "imported" | "internal";
  /**
   * Lowercase token naming the tool that produced the result; null when not reported.
   */
  tool_ref: string | null;
  /**
   * Attack category tokens the evaluation covered, at most 32. Tokens only, never attack text.
   *
   * @maxItems 32
   *
   * Items: Lowercase identifier token (source IDs, platforms, providers, kinds).
   */
  attack_categories: string[];
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  performed_at: string;
  /**
   * Pseudonymous person id of who ran the evaluation; null when not reported.
   */
  performed_by: string | null;
  findings_by_severity: SafetyFindingCounts;
  /**
   * Pass flag exactly as the tool reported it; null unless the tool reported one. NeuroSphere never derives it.
   */
  passed: boolean | null;
  /**
   * Pointers to where the evidence lives (an https location or an opaque artifact id), at most 50. No whitespace, query string or userinfo, so no signed URL is stored. Pointers only: the evidence itself is never copied here.
   *
   * @maxItems 50
   */
  evidence_refs: string[];
  /**
   * SHA-256 digest (lowercase hex) of the imported report artifact; null when none was imported.
   */
  imported_artifact_sha256: string | null;
  /**
   * Evaluation dataset the run used (optional; PRP-131 shows it on the card); null when not reported.
   */
  dataset?: SafetyDatasetRef | null;
  /**
   * Canonical pseudonymous principal id minted by the PRP-06 pseudonymizer: cloud:customer:entra:(person|principal):p-<64 hex>. Never a UPN, email address or raw directory object id.
   */
  recorded_by: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  recorded_at: string;
}
/**
 * Number of findings per severity as the tool reported them. Each count is an integer of 0 or more, or null when the tool did not report it: unknown is null, never 0.
 *
 * This interface was referenced by `SafetyEvaluationRecord`'s JSON-Schema
 * via the `definition` "findings_by_severity".
 */
export interface SafetyFindingCounts {
  critical: SafetyFindingCount;
  high: SafetyFindingCount;
  medium: SafetyFindingCount;
  low: SafetyFindingCount;
  info: SafetyFindingCount;
}
/**
 * Versioned reference to the evaluation dataset; ids only, never dataset content.
 *
 * This interface was referenced by `SafetyEvaluationRecord`'s JSON-Schema
 * via the `definition` "dataset_ref".
 */
export interface SafetyDatasetRef {
  /**
   * Lowercase identifier token (source IDs, platforms, providers, kinds).
   */
  dataset_id: string;
  /**
   * Lowercase identifier token (source IDs, platforms, providers, kinds).
   */
  dataset_version: string;
}
