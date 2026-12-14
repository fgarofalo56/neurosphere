/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Reference to the target asset in the customer catalog; a pointer, never fetched.
 */
export type ExternalAssetRef = string;

/**
 * The proposed diff of a lineage_push action: the agent-to-data lineage edges NeuroSphere would write into a customer's Microsoft Purview or Databricks Unity Catalog (PRP-110). It names edges by canonical id and external reference only, never asset content, and records a proposal, not a write; push-back happens only where a verified API accepts it and only through the shared action executor after confirmation and approval. At most 500 edges per export; the relation is reads or writes.
 */
export interface LineageEdgeExport {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase identifier of this export, unique per customer.
   */
  export_id: string;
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
   * Customer catalog the edges are proposed for.
   */
  target_system: "purview" | "unity_catalog";
  /**
   * @minItems 1
   * @maxItems 500
   */
  edges: [LineageEdgeExportEdge, ...LineageEdgeExportEdge[]];
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  generated_at: string;
}
/**
 * One agent-to-data lineage edge to push.
 *
 * This interface was referenced by `LineageEdgeExport`'s JSON-Schema
 * via the `definition` "edge".
 */
export interface LineageEdgeExportEdge {
  /**
   * Canonical ID (canonical_id.schema.json) whose type segment is 'agent' or 'agent_version'.
   */
  source_id: string;
  /**
   * Canonical ID (canonical_id.schema.json) whose type segment is 'grounding_source'.
   */
  target_id: string;
  relation_type: "reads" | "writes";
  external_target_ref: ExternalAssetRef;
  /**
   * How the edge is known in NeuroSphere: asserted, inferred or curated. The customer sees it before approving the push, so an inferred edge is never presented as a fact.
   */
  status: "asserted" | "inferred" | "curated";
  /**
   * Evidence references supporting the edge.
   *
   * @maxItems 20
   *
   * Items: Reference to an evidence record (trace, span, access log, audit record or steward decision). A pointer, never the evidence payload.
   */
  evidence_ids?: string[];
}
