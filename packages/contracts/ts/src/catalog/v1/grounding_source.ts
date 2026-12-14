/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Free-form lowercase labels; at most 32, no duplicates.
 *
 * @maxItems 32
 *
 * Items: Lowercase label token used for grouping and filtering catalog entities.
 */
export type Tags = string[];
/**
 * Sensitivity categories of a data asset; empty when none are declared or not yet assessed.
 *
 * @maxItems 10
 *
 * Items: Kind of sensitive data a data asset holds; sits beside classification, not instead of it. Open-ended: readers must tolerate unknown values.
 */
export type SensitivityCategories = (
  | "pii"
  | "phi"
  | "cui"
  | "pci"
  | "financial"
  | "biometric"
  | "credentials"
  | "export_controlled"
  | "legal_privileged"
  | "other"
)[];
/**
 * Reference to a role, scope or asset in a customer system (an Azure resource id, a storage or database URI, a catalog qualified name or a plain name); a pointer, never fetched. A query string, a control character and a user:password@ userinfo are refused, so no SAS token, signed URL or embedded credential can be stored. The user:password@ rule is a not clause that the generated models drop; the character rule is kept.
 */
export type ExternalAssetRef = string;

/**
 * GroundingSource/DataAsset: a data asset read, written or used for grounding (index, store, table, file share, knowledge base). One schema covers both names. Python validators: validate_canonical_id_fullmatch (Python re.search lets '$' match before a trailing newline; the suite re-checks every canonical ID with re.fullmatch), validate_customer_segment_matches (customer segment of every canonical ID equals customer_id), validate_timestamp_order (created_at <= updated_at).
 */
export interface GroundingSource {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Stable canonical ID of this entity. Canonical ID (canonical_id.schema.json) whose type segment is 'grounding_source'.
   */
  id: string;
  entity_type: "grounding_source";
  /**
   * Monotonic document version, incremented on every accepted write.
   */
  version: number;
  /**
   * Opaque optimistic-concurrency token. A mismatch on write returns the stale_version error.
   */
  etag: string;
  /**
   * Entity lifecycle state.
   */
  lifecycle_status: "draft" | "active" | "deprecated" | "retired";
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  created_at: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  updated_at: string;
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
   * Data classification label; unknown when not yet classified.
   */
  classification?: "public" | "internal" | "confidential" | "restricted" | "unknown";
  /**
   * Azure region holding the authoritative copy; null when unknown.
   */
  residency_region?: string | null;
  attributes?: Attributes;
  /**
   * Human-readable label for a non-person entity. Never a person's name.
   */
  display_name: string;
  asset_kind?:
    | "search_index"
    | "vector_store"
    | "database"
    | "table"
    | "file_store"
    | "knowledge_base"
    | "api"
    | "other"
    | "unknown";
  /**
   * Lowercase identifier token (source IDs, platforms, providers, kinds).
   */
  source_id: string;
  /**
   * Provider resource reference; a pointer, never fetched.
   */
  resource_ref?: string | null;
  /**
   * null when not assessed.
   */
  contains_personal_data?: boolean | null;
  tags?: Tags;
  /**
   * Deployment environment; the same vocabulary as TelemetryEvent.environment.
   */
  environment?: "production" | "staging" | "development" | "test" | "sandbox" | "unknown";
  sensitivity_categories?: SensitivityCategories;
  /**
   * Labels from a customer catalog or an operator, by reference (PRP-110). Empty when none. A steward-curated, locked value wins over a customer label, and a customer label wins over a NeuroSphere inference.
   *
   * @maxItems 32
   */
  external_labels?: ExternalLabel[];
  /**
   * Coarse geography of the authoritative copy; null when not declared (consumers derive it from residency_region).
   */
  residency_geography?:
    | (
        | "eu_eea"
        | "uk"
        | "switzerland"
        | "united_states"
        | "canada"
        | "asia_pacific"
        | "latin_america"
        | "middle_east_africa"
        | "other"
      )
    | null;
}
/**
 * Extension point: scalar values only (string, number, boolean, null); keys are lowercase snake_case. Nested objects and arrays are rejected.
 */
export interface Attributes {
  /**
   * This interface was referenced by `Attributes`'s JSON-Schema definition
   * via the `patternProperty` "^[a-z][a-z0-9_]{0,63}$".
   */
  [k: string]: string | number | boolean | null | undefined;
}
/**
 * A label a customer's own catalog (Microsoft Purview, Databricks Unity Catalog) or an operator applied to a data asset, copied by reference: identifiers and names only, never the asset's content. Precedence when NeuroSphere derives a sensitivity or classification (owner decision GD-11): a steward-curated value (locked) wins over a customer label, and a customer label wins over a NeuroSphere inference. A label never overrides a locked steward value; PRP-120 implements the rule.
 */
export interface ExternalLabel {
  /**
   * Where the label came from. Open-ended: readers must tolerate unknown values.
   */
  system: "purview" | "unity_catalog" | "manual";
  label_kind: "sensitivity_label" | "classification" | "tag";
  /**
   * Identifier of the label in the source system.
   */
  label_id: string;
  /**
   * Display name of the label in the source system.
   */
  label_name: string;
  /**
   * Reference to the asset in the source system; a pointer, never fetched.
   */
  source_asset_ref?: ExternalAssetRef | null;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  observed_at: string;
}
