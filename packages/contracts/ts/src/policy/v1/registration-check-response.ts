/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Pointer to a NeuroSphere record or an opaque artifact, never a URL: a canonical id (commercial: or government: prefix), an evaluation id written with the evaluation: prefix (evaluation:<evaluation id>), or an opaque id that contains no colon. Anything with a scheme, a query string, a fragment, userinfo, whitespace or a control character is refused, so no link, signed URL or token can be stored.
 */
export type RecordPointer = string;

/**
 * Answer to a registration check (PRP-110). result and exit_code are pinned together so a pipeline can gate on the exit code alone: pass is always 0, fail is always 1, and warn is 0 (decided, with a warning) or 2 (could not decide, or an error). Each check carries a reason code and an opaque evidence reference, never free text. The answer reports recorded state at decided_at; it is not a verdict about the system.
 */
export interface RegistrationCheckResponse {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  check_id: string;
  result: "pass" | "fail" | "warn";
  /**
   * 0 pass (or a decided warning), 1 fail, 2 unknown or error.
   */
  exit_code: 0 | 1 | 2;
  /**
   * Individual checks, at most 16.
   *
   * @maxItems 16
   */
  checks: RegistrationCheckItem[];
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  decided_at: string;
}
/**
 * Outcome of one check.
 *
 * This interface was referenced by `RegistrationCheckResponse`'s JSON-Schema
 * via the `definition` "check".
 */
export interface RegistrationCheckItem {
  /**
   * Open-ended: readers must tolerate unknown values.
   */
  check: "registered" | "approved" | "policy_clean" | "risk_assessed" | "safety_evaluated";
  status: "pass" | "fail" | "warn" | "not_applicable" | "unknown";
  /**
   * Machine reason code in snake_case, never free text (free text could carry names, UPNs or secrets into the audit trail).
   */
  reason_code: string;
  /**
   * Pointer to the record the check read: a canonical id, an evaluation id written evaluation:<evaluation id>, or an opaque id without a colon; never a URL. Null when none.
   */
  evidence_ref?: RecordPointer | null;
}
