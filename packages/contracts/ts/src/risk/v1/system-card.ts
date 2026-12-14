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
 * A generated agent or model card (PRP-110; written by PRP-131). Every field names where its value came from; a value that was not recorded is null with source_kind not_recorded, never an invented default. The card describes what is recorded in NeuroSphere and states no verdict. scope_note is a reason code set when a source was outside the reader's scope, so the card is incomplete for that reader.
 */
export interface SystemCard {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  card_id: string;
  card_kind: "agent_card" | "model_card";
  /**
   * Canonical id of the agent, agent version or model deployment the card describes.
   */
  subject_id: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  generated_at: string;
  /**
   * Card fields, at most 100.
   *
   * @maxItems 100
   */
  fields: SystemCardField[];
  /**
   * SHA-256 digest of the exported card document, lowercase hex.
   */
  export_sha256: string;
  /**
   * Reason code set when a source was outside the reader's scope; null otherwise.
   */
  scope_note?: string | null;
}
/**
 * One card field with its provenance.
 *
 * This interface was referenced by `SystemCard`'s JSON-Schema
 * via the `definition` "field".
 */
export interface SystemCardField {
  field_id: string;
  /**
   * Field text, 0 to 2000 characters, or null when not recorded. Recorded metadata only, never captured content.
   */
  value: string | null;
  source_kind: "catalog" | "evaluation" | "safety_evaluation" | "policy" | "risk" | "not_recorded";
  /**
   * Pointer to the source record: a canonical id, an evaluation id written evaluation:<evaluation id>, or an opaque id without a colon; never a URL. Null only when source_kind is not_recorded.
   */
  source_ref?: RecordPointer | null;
}
