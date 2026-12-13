/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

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
