/**
 * Every visible string of the incident pages (PRP-132). Status and severity are always written
 * out as words next to any colour.
 */

export const STATUS_LABELS: Readonly<Record<string, string>> = {
  open: "Open",
  acknowledged: "Acknowledged",
  mitigated: "Mitigated",
  resolved: "Resolved",
  closed: "Closed",
};

export const SEVERITY_LABELS: Readonly<Record<string, string>> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  critical: "Critical",
};

export const SOURCE_LABELS: Readonly<Record<string, string>> = {
  policy_violation: "Policy violations",
  budget_threshold: "Budget thresholds",
  recommendation: "Anomaly recommendations",
  control_failure: "Control evidence",
};

export const ENTRY_LABELS: Readonly<Record<string, string>> = {
  opened: "Opened",
  status_changed: "Status changed",
  linked: "Evidence linked",
  owner_changed: "Owner changed",
  note: "Comment",
  ticket_created: "Ticket linked",
  notification_sent: "Notification sent",
  action_proposed: "Action proposed",
  action_executed: "Action executed",
  signal_repeated: "Signal repeated",
  signal_cleared: "Source stopped reporting",
};

export const LINK_LABELS: Readonly<Record<string, string>> = {
  policy_violation: "Policy violation",
  recommendation: "Recommendation",
  interaction_record: "Interaction record",
  audit_record: "Audit record",
  map_node: "Map node",
  action_intent: "Action intent",
  control: "Control",
  budget: "Budget",
};

export function labelOf(labels: Readonly<Record<string, string>>, key: string): string {
  return labels[key] ?? key;
}

/** A pseudonymous person id, shortened for display (the full id is in the title attribute). */
export function personLabel(personId: string): string {
  const last = personId.split(":").pop() ?? personId;
  return last.length > 14 ? `${last.slice(0, 12)}…` : last;
}

export const STRINGS = {
  navLabel: "Incidents",
  pageTitle: "Incidents",
  pageSummary:
    "Incidents that alert rules opened from governance signals in the domains you can read.",
  detailTitle: "Incident",
  detailSummary: "One incident with its evidence, owner, status and timeline.",
  rulesTitle: "Alert rules",
  rulesSummary: "Rules that turn governance signals into incidents for the whole organization.",
  rulesLink: "Alert rules",
  loading: "Loading incidents",
  loadFailed: "Incidents could not be loaded",
  notEnabled: "Incidents",
  noAccess: "incidents",
  emptyTitle: "No incidents",
  emptyBody: "No alert rule has opened an incident in the domains you can read.",
  emptyNext: "Define an alert rule, or change the filters.",
  tableLabel: "Incidents",
  truncated: "Only the newest incidents are shown; narrow the filters to see others.",
  filters: {
    status: "Status",
    severity: "Severity",
    source: "Source",
    any: "Any",
    domainNote: "Filtered to the selected domain.",
  },
  columns: {
    incident: "Incident",
    status: "Status",
    severity: "Severity",
    source: "Source",
    opened: "Opened",
    signals: "Signals",
    owner: "Owner",
  },
  unassigned: "Unassigned",
  missingId: "No incident was named.",
  back: "All incidents",
  fields: {
    status: "Status",
    severity: "Severity",
    owner: "Owner",
    rule: "Alert rule",
    subject: "Subject",
    opened: "Opened",
    lastSignal: "Last signal",
    signals: "Signals grouped",
    previous: "Previous incident",
    domain: "Domain",
  },
  evidenceTitle: "Evidence",
  evidenceEmpty: "No evidence is linked.",
  affectedTitle: "Affected entities",
  openMap: "Open the domain map",
  openEntity: "Open the catalog entry",
  ticketsTitle: "Tickets",
  ticketsEmpty: "No ticket is linked.",
  timelineTitle: "Timeline",
  actionsTitle: "Actions",
  acknowledge: "Acknowledge",
  resolve: "Resolve",
  reopen: "Reopen",
  working: "Saving",
  assignLabel: "Assign to (pseudonymous person id)",
  assignHint: "The person must be able to read this domain.",
  assign: "Assign",
  commentLabel: "Comment (plain text, up to 2000 characters)",
  comment: "Add comment",
  readOnly:
    "You can read this incident; acknowledging, assigning, commenting and resolving need a domain steward.",
  repeatCount: (n: number) => `${n} repeats`,
  statusChange: (from: string, to: string) => `${from} to ${to}`,
  rules: {
    loading: "Loading alert rules",
    loadFailed: "Alert rules could not be loaded",
    empty: "No alert rule is defined.",
    tableLabel: "Alert rules",
    columns: {
      rule: "Rule",
      source: "Source",
      domain: "Domain",
      severity: "Severity",
      threshold: "Threshold",
      enabled: "State",
      actions: "Actions",
    },
    enabled: "Enabled",
    disabled: "Disabled",
    disable: "Disable",
    thresholdText: (count: number, minutes: number) => `${count} in ${minutes} min`,
    createTitle: "New alert rule",
    id: "Rule id",
    idHint: "Lowercase letters, digits, dots, dashes and underscores.",
    name: "Name",
    domain: "Domain id",
    source: "Source",
    minSeverity: "Lowest signal severity",
    severity: "Incident severity",
    threshold: "Signals to open an incident",
    window: "Window (minutes)",
    cooldown: "Cooldown after resolve (minutes)",
    submit: "Create rule",
    saving: "Creating",
    done: "Rule created.",
  },
} as const;
