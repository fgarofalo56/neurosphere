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
 * Workload identity an agent, tool, service or MCP server runs as (an Entra app registration, service principal or managed identity). It records who the workload is and where the record came from; the access it holds is carried on ENTITLED_TO edges. client_id is an identifier, never a credential: no secret, certificate or token is stored. attributes holds collection state written by the identity connector (PRP-118). Python validators: validate_canonical_id_fullmatch (Python re.search lets '$' match before a trailing newline; the suite re-checks every canonical ID with re.fullmatch), validate_customer_segment_matches (customer segment of every canonical ID equals customer_id), validate_timestamp_order (created_at <= updated_at).
 */
export interface WorkloadIdentity {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Stable canonical ID of this entity. Canonical ID (canonical_id.schema.json) whose type segment is 'workload_identity'.
   */
  id: string;
  entity_type: "workload_identity";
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
  /**
   * Kind of identity. Open-ended: readers must tolerate unknown values. entra_agent_id is used only if PRP-118's verification finds a documented API.
   */
  identity_kind:
    | "app_registration"
    | "service_principal"
    | "managed_identity_system"
    | "managed_identity_user"
    | "entra_agent_id"
    | "other";
  /**
   * Application (client) ID, lowercase hyphenated GUID, or null when unknown. An identifier, not a credential.
   */
  client_id?: string | null;
  /**
   * Azure resource ID of the identity or of the resource it belongs to; null when it has none.
   */
  resource_id?: string | null;
  /**
   * declared: stated by an operator or a registered manifest. discovered: found by a connector.
   */
  discovery: "declared" | "discovered";
  /**
   * Connector that discovered the identity; null when declared.
   */
  source_connector_id?: string | null;
  tags?: Tags;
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
