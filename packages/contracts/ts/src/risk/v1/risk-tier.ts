/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Pseudonymous person id of the person who made the determination.
 */
export type PersonId = string;

/**
 * The customer's recorded risk-tier determination for one AI system, with the questionnaire it was made from as evidence (PRP-110, owner decision GD-15). The tier is the customer's own recorded determination: the product never states a legal classification, and no field here is a verdict. determined_by, questionnaire_id and questionnaire_version are required so every determination names who made it and from which questionnaire. The framework tier tokens are placeholders to be verified by PRP-128 against the official sources; they are not authoritative.
 */
export interface RiskTierDetermination {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  determination_id: string;
  /**
   * Lowercase operator-chosen identifier.
   */
  ai_system_id: string;
  /**
   * Framework the customer used for the determination. Open-ended: readers must tolerate unknown values.
   */
  framework: "eu_ai_act" | "nist_ai_rmf" | "iso_42001" | "internal";
  /**
   * Tier the customer recorded. Open-ended: readers must tolerate unknown values. These tokens are placeholders to be verified by PRP-128 against the official sources, not authoritative, and are never a legal classification made by the product.
   */
  tier: "prohibited" | "high" | "limited" | "minimal" | "not_determined";
  /**
   * Lowercase operator-chosen identifier.
   */
  questionnaire_id: string;
  /**
   * Version of that questionnaire.
   */
  questionnaire_version: string;
  /**
   * The customer's answers, at most 100; at least one unless the tier is not_determined.
   *
   * @maxItems 100
   */
  answers: QuestionnaireAnswer[];
  determined_by: PersonId;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  determined_at: string;
  /**
   * Review item that approved the determination; null when none.
   */
  review_item_id?: string | null;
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
}
/**
 * One questionnaire answer.
 *
 * This interface was referenced by `RiskTierDetermination`'s JSON-Schema
 * via the `definition` "answer".
 */
export interface QuestionnaireAnswer {
  question_id: string;
  answer: "yes" | "no" | "unknown" | "not_applicable";
  /**
   * Optional customer note, at most 500 characters.
   */
  note?: string;
}
