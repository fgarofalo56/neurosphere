/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Pseudonymous person id of the author.
 */
export type PersonId = string;

/**
 * A customer-authored impact assessment for one AI system (PRP-110; container impact_assessments, declared by PRP-127). Section narratives are customer-authored text of at most 8000 characters: never captured content and never a NeuroSphere verdict. The narrative member is named narrative, not response, so the ingest body guard is not tripped. Approval is a recorded review outcome, not a statement about the system.
 */
export interface ImpactAssessment {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  assessment_id: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  ai_system_id: string;
  /**
   * Version of this assessment, incremented on every accepted write.
   */
  version: number;
  status: "draft" | "in_review" | "approved" | "rejected" | "superseded";
  /**
   * Lowercase operator-chosen identifier.
   */
  template_id: string;
  /**
   * Assessment sections, at most 50.
   *
   * @maxItems 50
   */
  sections: ImpactAssessmentSection[];
  /**
   * Review item that decides the assessment; null before review.
   */
  review_item_id: string | null;
  /**
   * When the assessment was approved; null until then.
   */
  approved_at: string | null;
  /**
   * Audit record of the approval; null until approved.
   */
  audit_id: string | null;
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
  authored_by: PersonId;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  created_at: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  updated_at: string;
}
/**
 * One assessment section with customer-authored narrative text.
 *
 * This interface was referenced by `ImpactAssessment`'s JSON-Schema
 * via the `definition` "section".
 */
export interface ImpactAssessmentSection {
  section_id: string;
  title: string;
  /**
   * Customer-authored text, 0 to 8000 characters. Never captured content and never a NeuroSphere verdict.
   */
  narrative: string;
  /**
   * Control ids the section addresses (the control_id grammar of compliance/v1 Control), at most 32.
   *
   * @maxItems 32
   */
  control_ids: string[];
}
