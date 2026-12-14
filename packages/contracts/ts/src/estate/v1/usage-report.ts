/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Aggregate usage of one SaaS or developer AI assistant over one reporting period, as the vendor declares it (PRP-110; written by the estate connectors PRP-122 to PRP-126). Only aggregates are stored: no per-user rows, no prompts, no completions. A metric value is a number >= 0, or null when the vendor did not report it: unknown is null, never 0. Granularity is whatever the vendor declares and is never re-bucketed here.
 */
export interface UsageReport {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Report identifier, unique per customer.
   */
  report_id: string;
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
   * Assistant the report describes. Open-ended: readers must tolerate unknown values. Connector build order is decided by the connector PRPs, not by this list.
   */
  source_system:
    | "m365_copilot"
    | "copilot_studio"
    | "github_copilot"
    | "cursor"
    | "openai_enterprise"
    | "anthropic_claude"
    | "claude_code"
    | "other";
  /**
   * Connector that collected the report.
   */
  connector_id: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  period_start: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  period_end: string;
  /**
   * Bucket size as declared by the vendor.
   */
  granularity: "day" | "week" | "month" | "period_total";
  /**
   * Aggregate metrics; at most 64.
   *
   * @maxItems 64
   */
  metrics: UsageMetric[];
  /**
   * True when the vendor can report per-user figures. Aggregates only are stored whatever this says.
   */
  per_user_available: boolean;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  collected_at: string;
}
/**
 * One aggregate figure. Unknown is null, never 0.
 *
 * This interface was referenced by `UsageReport`'s JSON-Schema
 * via the `definition` "metric".
 */
export interface UsageMetric {
  /**
   * Open-ended: readers must tolerate unknown values.
   */
  metric:
    | "seats_assigned"
    | "seats_active"
    | "active_users"
    | "interactions"
    | "suggestions_shown"
    | "suggestions_accepted"
    | "lines_accepted"
    | "agents_published"
    | "cost"
    | "sign_ins"
    | "consent_grants_admin"
    | "consent_grants_user"
    | "tokens";
  /**
   * Vendor feature the figure belongs to, as a lowercase token; null for the whole product.
   */
  feature?: string | null;
  /**
   * Figure as reported, or null when unknown. Never 0 for unknown.
   */
  value: number | null;
  unit: "count" | "currency" | "tokens";
  /**
   * ISO 4217 code when the unit is currency and a value is present; null for every other unit.
   */
  currency?: string | null;
  /**
   * Set when the vendor withholds a figure for privacy: the figure exists but is smaller than this number (2 to 1000), so value is null. Unknown stays null in both fields: a null value with a null suppressed_below means the vendor did not report it.
   */
  suppressed_below?: number | null;
}
