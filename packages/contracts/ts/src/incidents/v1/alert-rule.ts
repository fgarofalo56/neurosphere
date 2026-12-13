/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Lowest signal severity that counts toward the threshold.
 */
export type PolicySeverity = "low" | "medium" | "high" | "critical";
/**
 * Severity the rule sets on the incident it opens; a signal source may raise it.
 */
export type PolicySeverity1 = "low" | "medium" | "high" | "critical";

/**
 * An operator-defined rule that turns a governance signal into a notification, an incident or both (PRP-110; container alert_rules, declared by PRP-127; evaluated by PRP-132). A rule names a signal source, the conditions that must hold within a time window, and what to do on a match. It carries no recipients (subscriptions decide who is told) and no captured content. severity is the severity the rule sets on the incident it opens; cooldown_minutes is how long after an incident resolves before the same subject may open a new one.
 */
export interface AlertRule {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Lowercase operator-chosen identifier, unique per customer.
   */
  alert_rule_id: string;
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
   * Signal source the rule watches. Open-ended: readers must tolerate unknown values.
   */
  source:
    | "policy_violation"
    | "budget_threshold"
    | "recommendation"
    | "control_failure"
    | "capture_failure";
  conditions: AlertRuleConditions;
  on_match: "notify" | "open_incident" | "notify_and_open_incident";
  enabled: boolean;
  severity: PolicySeverity1;
  /**
   * Minutes after an incident resolves before the same subject may open a new one, 1 to 1440 (default 15).
   */
  cooldown_minutes?: number;
}
/**
 * What must hold within the window for the rule to match. The list filters narrow the source and default to empty, which means every policy, kind or control.
 *
 * This interface was referenced by `AlertRule`'s JSON-Schema
 * via the `definition` "conditions".
 */
export interface AlertRuleConditions {
  min_severity: PolicySeverity;
  /**
   * Policy ids the rule is limited to, at most 32; empty means every policy.
   *
   * @maxItems 32
   *
   * Items: Lowercase operator-chosen identifier.
   */
  policy_ids?: string[];
  /**
   * Recommendation kinds the rule is limited to, at most 16; empty means every kind.
   *
   * @maxItems 16
   */
  recommendation_kinds?: string[];
  /**
   * Control ids the rule is limited to, at most 32; empty means every control.
   *
   * @maxItems 32
   */
  control_ids?: string[];
  /**
   * Number of matching signals within the window that triggers the rule, 1 to 1000.
   */
  count_threshold: number;
  /**
   * Length of the evaluation window in minutes, 1 to 10080 (one week).
   */
  window_minutes: number;
}
