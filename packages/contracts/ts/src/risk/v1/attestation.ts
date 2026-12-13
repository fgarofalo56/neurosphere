/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * One owner's recorded statement about one agent or agent version (PRP-110; written by PRP-130). It records that a named person made a statement on a date, not that the statement is true. campaign_id is an opaque record id: the campaign model stays core-local in PRP-130 because no other consumer reads it over the wire.
 */
export interface Attestation {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  attestation_id: string;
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
   * Canonical id of the agent or agent version the statement is about.
   */
  subject_id: string;
  attestation_kind: "owner_recertification" | "agent_attestation";
  /**
   * Opaque campaign record id; null for an attestation outside a campaign.
   */
  campaign_id: string | null;
  /**
   * Statement the owner made. Open-ended: readers must tolerate unknown values.
   */
  statement_code: "still_owned" | "still_needed" | "config_reviewed" | "retire_requested";
  status: "pending" | "attested" | "overdue" | "waived";
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  due_at: string;
  /**
   * Pseudonymous person id of the owner asked to attest.
   */
  attested_by: string;
  /**
   * When the statement was made; null until then.
   */
  attested_at: string | null;
  /**
   * Opaque ids of evidence the owner cited, at most 50.
   *
   * @maxItems 50
   */
  evidence_ids: string[];
}
