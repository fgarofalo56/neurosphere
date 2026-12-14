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
 * A customer-declared AI system in the risk register (PRP-110; container ai_systems, declared by PRP-127): a named group of agents, agent versions and model deployments with an owner and an intended use. The grouping, the owners and the intended use are the customer's own statements; NeuroSphere does not verify them and attaches no verdict to the system.
 */
export interface AiSystem {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier, unique per customer.
   */
  ai_system_id: string;
  /**
   * Version of this record, incremented on every accepted write.
   */
  version: number;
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
   * Human-readable label shown in the console. Not an identity attribute: never a person's name, UPN or email.
   */
  display_name: string;
  /**
   * Canonical ids of the member agents, agent versions and model deployments (1 to 64).
   *
   * @minItems 1
   * @maxItems 64
   */
  member_ids: [string, ...string[]];
  /**
   * Pseudonymous person ids of the owners; never a name, UPN or email address.
   *
   * @maxItems 16
   */
  owner_ids: PersonId[];
  /**
   * Customer-authored statement of the intended use, at most 2000 characters. Never captured content and never a NeuroSphere verdict.
   */
  intended_use: string;
  state: "draft" | "registered" | "retired";
  /**
   * Identifier of the RiskTierDetermination that is current for this system; null before one is recorded.
   */
  current_determination_id: string | null;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  created_at: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  updated_at: string;
}
