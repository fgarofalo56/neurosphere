/**
 * Strings for the violation, evidence and exception pages (PRP-106 item 4). Shared labels live in
 * `strings.ts`; nothing here is added to it.
 */

/** Server bounds (`ExceptionRequestBody`): justification text 1 to 1000 characters. */
export const JUSTIFICATION_MAX = 1000;

/**
 * The exception ceiling the UI enforces up front. The server maximum is
 * `NS_GOVPOLICY_EXCEPTION_MAX_DAYS` (default 90, contract ceiling 365) and stays authoritative:
 * a longer expiry the server would still refuse comes back as 422 `invalid_exception_expiry`.
 */
export const EXCEPTION_MAX_DAYS = 90;

/**
 * Reason codes offered in the request dialog. The server accepts any code matching
 * `^[a-z][a-z0-9_]{0,63}$` (it defines no closed list), so this list is a UI convenience that
 * satisfies the same pattern.
 */
export const REASON_CODES: readonly { readonly code: string; readonly label: string }[] = [
  { code: "business_continuity", label: "Business continuity" },
  { code: "migration_in_progress", label: "Migration in progress" },
  { code: "compensating_control", label: "Compensating control in place" },
  { code: "vendor_dependency", label: "Vendor dependency" },
  { code: "pending_remediation", label: "Remediation scheduled" },
  { code: "other", label: "Other (explain below)" },
];

export const VIOLATION_STRINGS = {
  list: {
    title: "Policy violations",
    description:
      "Violations the policy engine recorded in this domain. Metadata only: no interaction text is shown here.",
    filters: "Filters",
    status: "Status",
    severity: "Severity",
    policy: "Policy id",
    ruleKind: "Rule kind",
    any: "Any",
    apply: "Apply filters",
    clear: "Clear filters",
    ruleKindHint:
      "Rule kind is filtered here, on the rows already loaded: the server filters only by rule id. Load more pages to widen the match.",
    heading: "Violations",
    empty: "No violations match in this domain.",
    loadMore: "Load more",
    noMatchLoaded: "No loaded violation matches this rule kind.",
    domainRequired: "Select a domain to see its violations.",
    columns: {
      subject: "Subject",
      rule: "Rule",
      policy: "Policy",
      severity: "Severity",
      status: "Status",
      lastSeen: "Last seen",
      open: "Open",
    },
    open: "Open violation",
  },
  detail: {
    title: "Policy violation",
    description: "One violation with its evidence and exceptions.",
    subject: "Subject",
    rule: "Rule",
    policy: "Policy",
    status: "Status",
    severity: "Severity",
    firstSeen: "First seen",
    lastSeen: "Last seen",
    occurrences: "Occurrences",
    evidence: "Evidence",
    noEvidence: "This violation carries no evidence references.",
    evidenceMetadata: "Metadata only. Interaction text is never loaded on this page.",
    auditRecordNote: "Open the audit log for this domain and find this record id:",
    textOnly: "No page for this evidence kind; the reference is shown as text.",
    exceptions: "Exceptions for this violation",
    noExceptions: "No exceptions were requested for this violation.",
    reviewItem: "Review item",
    related: "Related",
    request: "Request exception",
    notFound: "This violation was not found in the selected domain.",
    idRequired: "Open a violation from the violations list.",
  },
  request: {
    title: "Request an exception",
    intro:
      "Opens a review item. A reviewer decides in the review queue; this page cannot approve or reject.",
    reason: "Reason",
    reasonPlaceholder: "Choose a reason",
    justification: "Justification",
    counter: (used: number): string => `${used} of ${JUSTIFICATION_MAX} characters`,
    expiry: "Expires on",
    expiryHint: (days: number): string => `A date after today and within ${days} days.`,
    submit: "Send request",
    sending: "Sending",
    cancel: "Cancel",
    close: "Close",
    reasonRequired: "Choose a reason.",
    justificationRequired: "Enter a justification.",
    justificationTooLong: `The justification is limited to ${JUSTIFICATION_MAX} characters.`,
    expiryRequired: "Choose an expiry date.",
    expiryPast: "The expiry must be after today.",
    expiryTooLate: (days: number): string => `The expiry must be within ${days} days from today.`,
    requested: "Exception requested",
    requestedBody: "A review item was opened. Track the decision in the review queue.",
    viewReview: "Open the review item",
    refusedFallback: "The server refused this request.",
  },
  exceptions: {
    title: "Policy exceptions",
    description: "Exceptions you can read in this domain, with their review items.",
    filters: "Filters",
    status: "Status",
    any: "Any",
    heading: "Exceptions",
    empty: "No exceptions match in this domain.",
    loadMore: "Load more",
    domainRequired: "Select a domain to see its exceptions.",
    columns: {
      status: "Status",
      subject: "Subject",
      rule: "Rule",
      requester: "Requester",
      expires: "Expires",
      review: "Review item",
    },
    openReview: "Open review item",
    noReview: "none",
  },
  errors: {
    unavailableTitle: "Policy service unavailable",
    unavailable: "The policy service could not answer. Nothing was changed. Try again later.",
    loadFailed: "Could not load this. Try again.",
  },
} as const;
