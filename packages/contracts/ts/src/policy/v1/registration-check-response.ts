/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Answer to a registration check (PRP-110). result and exit_code travel together: 0 is pass, 1 is fail, 2 is unknown or error, so a pipeline can gate on the exit code alone. Each check carries a reason code and an opaque evidence reference, never free text. The answer reports recorded state at decided_at; it is not a verdict about the system.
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
   * 0 pass, 1 fail, 2 unknown or error.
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
   * Opaque pointer to the record the check read; null when none.
   */
  evidence_ref?: string | null;
}
