/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Canonical pseudonymous person id minted by the PRP-06 pseudonymizer: cloud:customer:entra:person:p-<64 hex>. The principal_id grammar restricted to the person kind, for fields where a service principal is never a valid value (owners, authors, attesters, determiners). Never a UPN, email address or raw directory object id.
 */
export type PersonId = string;

/**
 * One attestation obligation and, once made, the statement that answers it (PRP-110; written by PRP-130). The subject is an owner record for owner_recertification and an agent or agent version for agent_attestation. Until status is attested, statement_code, attested_by and attested_at are null: a pending, overdue or waived obligation never carries a statement nobody made. It records that a named person made a statement on a date, not that the statement is true. campaign_id is an opaque record id: the campaign model stays core-local in PRP-130 because no other consumer reads it over the wire.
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
   * Canonical id of the agent, agent version or owner record the obligation is about.
   */
  subject_id: string;
  attestation_kind: "owner_recertification" | "agent_attestation";
  /**
   * Opaque campaign record id; null for an attestation outside a campaign.
   */
  campaign_id: string | null;
  /**
   * Statement the person made; null until status is attested. Open-ended: readers must tolerate unknown values.
   */
  statement_code: ("still_owned" | "still_needed" | "config_reviewed" | "retire_requested") | null;
  status: "pending" | "attested" | "overdue" | "waived";
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  due_at: string;
  /**
   * Pseudonymous person id of the person who made the statement, derived by the server; null until status is attested.
   */
  attested_by: PersonId | null;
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
