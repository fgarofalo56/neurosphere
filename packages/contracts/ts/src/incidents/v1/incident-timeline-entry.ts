/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Lifecycle state of an incident. A reopened incident returns to open.
 */
export type IncidentStatus = "open" | "acknowledged" | "mitigated" | "resolved" | "closed";

/**
 * One append-only entry in an incident's timeline (PRP-110; written by PRP-132). Entries carry ids, a kind and, for a person's comment, bounded customer-authored text in note; never captured content. signal_repeated records a repeat of the grouped signal (repeat_count is the running count once repeats are summarised, null otherwise) and signal_cleared records that the source stopped reporting it; neither resolves the incident, a person does. cloud, customer_id and domain_id repeat the incident's partition so the entry can be scope-filtered on its own.
 */
export interface IncidentTimelineEntry {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Identifier of a record inside a policy or configuration document (assignment, grant, budget, item).
   */
  entry_id: string;
  /**
   * Identifier of a record inside a policy or configuration document (assignment, grant, budget, item).
   */
  incident_id: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  at: string;
  /**
   * What happened. Open-ended: readers must tolerate unknown values.
   */
  entry_kind:
    | "opened"
    | "status_changed"
    | "linked"
    | "owner_changed"
    | "note"
    | "ticket_created"
    | "notification_sent"
    | "action_proposed"
    | "action_executed"
    | "signal_repeated"
    | "signal_cleared";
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
   * Running number of repeats this entry summarises (1 or more); null unless entry_kind is signal_repeated.
   */
  repeat_count: number | null;
  /**
   * Pseudonymous principal that caused the entry; null for a worker.
   */
  actor_id: string | null;
  /**
   * Status before the change; set for status_changed, null otherwise.
   */
  status_from: IncidentStatus | null;
  /**
   * Status after the change; set for status_changed, null otherwise.
   */
  status_to: IncidentStatus | null;
  /**
   * Opaque id of the thing the entry is about (a linked record, a ticket key, an intent id); null when there is none.
   */
  ref: string | null;
  /**
   * Plain-text comment written by a person, 0 to 2000 characters (empty for system entries). Customer-authored text, never captured content and never a NeuroSphere verdict; never rendered as markup.
   */
  note: string;
}
