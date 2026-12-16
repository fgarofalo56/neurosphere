/**
 * Strings shared by every governance policy page (PRP-106). Page-specific strings live in
 * per-page modules. A missing value is the word "unknown", never 0 and never blank; a value this
 * UI does not know (the wire enums are open-ended) is shown as received.
 */
export const UNKNOWN = "unknown";

export const SHARED_STRINGS = {
  unknown: UNKNOWN,
  loading: "Loading",
  empty: "Nothing to show for this domain yet.",
  forbidden: "You do not have access to governance policy in this domain.",
  forbiddenHint: "Ask a domain steward or an administrator for the govpolicy.read permission.",
  failed: "Could not load this. Try again.",
  noEditor: "no editor in this version",
  stateChange: "NeuroSphere state change",
} as const;

export const POLICY_STATUS_LABELS: Readonly<Record<string, string>> = {
  draft: "Draft",
  published: "Published",
  retired: "Retired",
};

export const MODE_LABELS: Readonly<Record<string, string>> = {
  off: "Off",
  audit: "Audit (record only)",
  enforce: "Enforce",
};

export const SEVERITY_LABELS: Readonly<Record<string, string>> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  critical: "Critical",
};

export const VIOLATION_STATUS_LABELS: Readonly<Record<string, string>> = {
  open: "Open",
  excepted: "Excepted",
  resolved: "Resolved",
  superseded: "Superseded",
};

/**
 * PRP-142: what happened and what state it is in, in plain words, instead of the enum value.
 * A status this UI does not know is shown as received.
 */
export const VIOLATION_STATUS_PHRASES: Readonly<Record<string, string>> = {
  open: "Found, not yet resolved",
  excepted: "Found, covered by an approved exception",
  resolved: "Found, then resolved",
  superseded: "Replaced by a newer finding",
};

export function violationPhrase(status: string | null | undefined): string {
  if (status === null || status === undefined || status === "") return UNKNOWN;
  return VIOLATION_STATUS_PHRASES[status] ?? status;
}

export const EXCEPTION_STATUS_LABELS: Readonly<Record<string, string>> = {
  requested: "Requested",
  approved: "Approved",
  rejected: "Rejected",
  expired: "Expired",
  revoked: "Revoked",
};

export const BINDING_STATE_LABELS: Readonly<Record<string, string>> = {
  pending: "Pending",
  applied: "Applied",
  failed: "Failed",
  drifted: "Drifted",
  not_supported: "Not supported",
};

export const POINT_LABELS: Readonly<Record<string, string>> = {
  gateway: "Gateway",
  tool_call: "Tool call",
  mcp_server: "MCP server",
  mcp_client: "MCP client",
  sdk: "SDK guard",
  budget: "Budget",
  registration: "Registration",
};

export const EVIDENCE_KIND_LABELS: Readonly<Record<string, string>> = {
  catalog_entity: "Catalog entity",
  relation: "Relationship",
  interaction_record: "Interaction record",
  aggregate_window: "Aggregate window",
  audit_record: "Audit record",
  telemetry_event: "Telemetry event",
  budget_status: "Budget status",
};

export const RULE_KIND_LABELS: Readonly<Record<string, string>> = {
  model_allow_list: "Model allow list",
  data_sensitivity_access: "Data sensitivity access",
  residency: "Residency",
  budget: "Budget",
  required_owner: "Required owner",
  required_attestation: "Required attestation",
  required_approval: "Required approval",
  content_rule: "Content rule",
  registration_required: "Registration required",
};

/** Label for a wire value: missing is "unknown"; a value outside the map is shown as received. */
export function labelOf(
  labels: Readonly<Record<string, string>>,
  value: string | null | undefined,
): string {
  if (value === null || value === undefined || value === "") return UNKNOWN;
  return labels[value] ?? value;
}

/** A count for display: a missing value is "unknown", never 0. */
export function countText(value: number | null | undefined): string {
  return value === null || value === undefined ? UNKNOWN : String(value);
}
