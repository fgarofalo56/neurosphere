/**
 * Response shapes of the incident API (services/api/neurosphere_api/incidents/models.py). An
 * incident carries ids and links only; a comment note is plain text and never rendered as markup.
 */
export type IncidentStatus = "open" | "acknowledged" | "mitigated" | "resolved" | "closed";
export type Severity = "low" | "medium" | "high" | "critical";
export type SignalSource =
  "policy_violation" | "budget_threshold" | "recommendation" | "control_failure";

export interface LinkView {
  readonly link_kind: string;
  readonly ref: string;
}

export interface TicketView {
  readonly system: string;
  readonly ticket_key: string;
  readonly url: string;
  readonly created_at: string;
}

export interface IncidentView {
  readonly incident_id: string;
  readonly version: number;
  readonly etag: string;
  readonly domain_id: string;
  readonly title: string;
  readonly severity: string;
  readonly status: string;
  readonly source: string | null;
  readonly owner_id: string | null;
  readonly alert_rule_id: string | null;
  readonly subject_id: string | null;
  readonly opened_at: string;
  readonly acknowledged_at: string | null;
  readonly resolved_at: string | null;
  readonly last_signal_at: string;
  readonly signal_count: number;
  readonly previous_incident_id: string | null;
  readonly links: readonly LinkView[];
  readonly affected_entity_ids: readonly string[];
  readonly ticket_refs: readonly TicketView[];
}

export interface TimelineEntryView {
  readonly entry_id: string;
  readonly at: string;
  readonly entry_kind: string;
  readonly actor_id: string | null;
  readonly status_from: string | null;
  readonly status_to: string | null;
  readonly ref: string | null;
  readonly repeat_count: number | null;
  readonly note: string;
}

export interface IncidentDetailView extends IncidentView {
  readonly timeline: readonly TimelineEntryView[];
}

export interface IncidentList {
  readonly available: boolean;
  readonly unavailable_reason?: string | null;
  readonly items: readonly IncidentView[];
  readonly truncated: boolean;
}

export interface RuleConditions {
  readonly min_severity: string;
  readonly count_threshold: number;
  readonly window_minutes: number;
  readonly policy_ids?: readonly string[] | null;
  readonly recommendation_kinds?: readonly string[] | null;
  readonly control_ids?: readonly string[] | null;
}

export interface RuleView {
  readonly alert_rule_id: string;
  readonly version: number;
  readonly etag: string;
  readonly domain_id: string;
  readonly display_name: string;
  readonly source: string;
  readonly conditions: RuleConditions;
  readonly on_match: string;
  readonly enabled: boolean;
  readonly severity: string;
  readonly cooldown_minutes: number;
}

export interface RuleList {
  readonly available: boolean;
  readonly unavailable_reason?: string | null;
  readonly items: readonly RuleView[];
}

export interface RuleCreateBody {
  readonly alert_rule_id: string;
  readonly display_name: string;
  readonly domain_id: string;
  readonly source: string;
  readonly conditions: RuleConditions;
  readonly on_match: string;
  readonly enabled: boolean;
  readonly severity: string;
  readonly cooldown_minutes: number;
}
