/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Operator configuration that maps the labels of one customer catalog system (Microsoft Purview, Databricks Unity Catalog or manual) onto NeuroSphere sensitivity categories and classification; the body of admin_kind label_mapping (PRP-110; core refuses the kind until PRP-120 registers it). A mapping only translates label identifiers; it never copies asset content. Precedence (owner decision GD-11): a steward-curated, locked value wins over a customer label mapped here, and a mapped customer label wins over a NeuroSphere inference; PRP-120 implements the rule.
 */
export interface LabelMapping {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier, unique per customer.
   */
  mapping_id: string;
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
   * Customer catalog the labels come from. Open-ended: readers must tolerate unknown values.
   */
  system: "purview" | "unity_catalog" | "manual";
  /**
   * One entry per source label; at most 512.
   *
   * @maxItems 512
   */
  entries: LabelMappingEntry[];
  /**
   * Version of this mapping document, incremented on every accepted write.
   */
  version: number;
}
/**
 * Maps one source label to NeuroSphere sensitivity categories and, optionally, a classification.
 *
 * This interface was referenced by `LabelMapping`'s JSON-Schema
 * via the `definition` "entry".
 */
export interface LabelMappingEntry {
  label_kind: "sensitivity_label" | "classification" | "tag";
  label_id: string;
  /**
   * @minItems 1
   * @maxItems 10
   *
   * Items: Kind of sensitive data a data asset holds; sits beside classification, not instead of it. Open-ended: readers must tolerate unknown values.
   */
  sensitivity_categories: [
    (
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
    ),
    ...(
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
    )[],
  ];
  /**
   * Classification the label implies; null leaves the classification unchanged.
   */
  classification?: ("public" | "internal" | "confidential" | "restricted" | "unknown") | null;
}
