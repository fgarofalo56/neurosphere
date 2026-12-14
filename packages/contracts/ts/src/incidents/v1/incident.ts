/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * How serious a violation of the policy or rule is.
 */
export type PolicySeverity = "low" | "medium" | "high" | "critical";
/**
 * Lifecycle state of an incident. A reopened incident returns to open.
 *
 * This interface was referenced by `Incident`'s JSON-Schema
 * via the `definition` "status".
 */
export type IncidentStatus = "open" | "acknowledged" | "mitigated" | "resolved" | "closed";
/**
 * Canonical pseudonymous person id minted by the PRP-06 pseudonymizer: cloud:customer:entra:person:p-<64 hex>. The principal_id grammar restricted to the person kind, for fields where a service principal is never a valid value (owners, authors, attesters, determiners). Never a UPN, email address or raw directory object id.
 */
export type PersonId = string;

/**
 * A group of repeated governance signals that a team owns and closes (PRP-110; container incidents, declared by PRP-127; written by PRP-132). One incident is open per alert rule and subject; a repeat of the signal moves last_signal_at and raises signal_count instead of opening another. An incident carries ids and links only: never captured content, never a prompt or a model output. title is a short label built from a fixed template. subject_id is the canonical id of the grouped subject, or null for a signal with no single subject. An incident opened after an earlier one resolved names it in previous_incident_id.
 */
export interface Incident {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Identifier of a record inside a policy or configuration document (assignment, grant, budget, item).
   */
  incident_id: string;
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
   * Short label built from a fixed template, 1 to 200 characters, no control characters. Never captured content.
   */
  title: string;
  severity: PolicySeverity;
  status: IncidentStatus;
  /**
   * Pseudonymous person id of the owner; null while unassigned.
   */
  owner_id: PersonId | null;
  /**
   * Rule that opened the incident; null for an incident opened by hand.
   */
  alert_rule_id: string | null;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  opened_at: string;
  /**
   * When the incident was first acknowledged; null before that.
   */
  acknowledged_at: string | null;
  /**
   * When the incident was last resolved; required once status is resolved or closed.
   */
  resolved_at: string | null;
  /**
   * Links to the evidence behind the incident, at most 100. Ids only.
   *
   * @maxItems 100
   */
  links: IncidentLink[];
  /**
   * Canonical ids of the catalog entities the incident affects, at most 100.
   *
   * @maxItems 100
   *
   * Items: Canonical id cloud:customer:source:type:id (PRP-01 clarification 7). Grammar owned by catalog/v1; duplicated here as a pattern so admin v1 has no cross-area dependency.
   */
  affected_entity_ids: string[];
  /**
   * Tickets created for the incident in external trackers, at most 8.
   *
   * @maxItems 8
   */
  ticket_refs: TicketRef[];
  /**
   * Correlation id propagated to audit records.
   */
  correlation_id: string;
  /**
   * Canonical id of the subject the signals are grouped by; null when the signal has no single subject.
   */
  subject_id: string | null;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  last_signal_at: string;
  /**
   * Number of signals grouped into this incident, at least 1 (the one that opened it).
   */
  signal_count: number;
  /**
   * Incident for the same rule and subject that resolved before this one opened; null otherwise.
   */
  previous_incident_id?: string | null;
}
/**
 * A link from an incident to one piece of evidence: a kind and an opaque id, never the evidence itself.
 *
 * This interface was referenced by `Incident`'s JSON-Schema
 * via the `definition` "link".
 */
export interface IncidentLink {
  /**
   * What the ref points at. Open-ended: readers must tolerate unknown values.
   */
  link_kind:
    | "policy_violation"
    | "recommendation"
    | "interaction_record"
    | "audit_record"
    | "map_node"
    | "action_intent"
    | "control"
    | "budget";
  /**
   * Reference to an evidence record (trace, span, access log, audit record or steward decision). A pointer, never the evidence payload.
   */
  ref: string;
}
/**
 * Reference to a ticket created in an external tracker for an incident (PRP-110; written by PRP-133 after the governed ticket_create action verified the ticket). Ids and a link only: no ticket title, body or comment is stored here. The url carries no query string, fragment or userinfo, so no signed or credential-bearing link can be stored.
 */
export interface TicketRef {
  /**
   * Ticket system the ticket lives in. Open-ended: readers must tolerate unknown values.
   */
  system: "github_issues" | "servicenow" | "jira";
  /**
   * The system's own ticket reference, such as an issue number or a project key and number. An identifier, not a credential.
   */
  ticket_key: string;
  /**
   * HTTPS link to the ticket with no query string, fragment or userinfo.
   */
  url: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  created_at: string;
  /**
   * Id of the ticket_create action intent that created the ticket.
   */
  intent_id: string;
  /**
   * Id of the audit record written for the creation.
   */
  audit_id: string;
}
