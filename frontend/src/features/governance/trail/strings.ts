import type { TrailStepName, TrailStepStatus } from "./types";

export const STRINGS = {
  pageTitle: "Governance trail",
  pageDescription:
    "The ten-step chain behind one policy violation, assembled from records that already exist.",
  pageHelp:
    "Ids, times and actor pseudonyms only; no interaction content is shown. A step with no evidence is shown as missing and never filled in.",
  emptyNext: "Choose a violation from the violations list",
  emptyTitle: "No violation selected",
  emptyBody:
    "Open a violation and follow its Governance trail link, or add ?violation_id= to this address.",
  loading: "Loading governance trail",
  failedTitle: "The governance trail could not be loaded",
  forbiddenWorkspace: "the governance trail (it needs audit.read on the violation's domain)",
  notFoundTitle: "Violation not found",
  notFoundBody: "The service reports no such violation, or it is outside the domains you can read.",
  invalidTitle: "Not a valid violation id",
  invalidBody: "The violation id must be a UUID.",
  unavailableTitle: "Governance is not enabled",
  unavailableBody:
    "The service reports that the governance plane is off in this deployment. This is not an empty trail.",
  reference: (id: string): string => `Reference: ${id}.`,
  violationLabel: "Violation",
  domainLabel: "Domain",
  stepsLabel: "Trail steps",
  completeTitle: "Complete trail",
  completeBody: "All ten steps have evidence.",
  incompleteTitle: "Incomplete trail",
  incompleteBody: (missing: number, failed: number): string =>
    `${missing} of the ten steps have no evidence and ${failed} failed. Missing steps are shown as missing and are never filled in.`,
  chainVerifiedTitle: "Audit chain verified",
  chainVerifiedBody: "The hash chain over the gathered audit records checked out.",
  chainUnverifiedTitle: "Audit chain not verified",
  chainUnverifiedBody:
    "The hash chain check did not pass over the gathered audit records. That means a record is altered or out of order, or no audit record could be gathered for this trail. Treat the steps as unproven until the audit log is checked.",
  truncatedTitle: "Trail truncated",
  truncatedBody:
    "A size bound was reached while gathering evidence, so the trail may omit evidence that exists.",
  at: "Time",
  actor: "Actor (pseudonym)",
  actorNone: "none recorded",
  timeNone: "no time recorded",
  sources: "Sources",
  sourcesNone: "none",
  auditRecords: "Audit records",
  openAuditLog: "Open the audit log for this domain",
  openNotifications: "Open notification deliveries",
  decision: (id: string): string => `Decision ${id}`,
  stepName: {
    registered: "1. Agent registered",
    approved: "2. Registration approved",
    captured: "3. Interactions captured",
    classified: "4. Interactions classified",
    violation_opened: "5. Violation opened",
    notified: "6. Owners notified",
    fix_proposed: "7. Fix proposed",
    fix_approved: "8. Fix approved",
    fix_verified: "9. Fix verified",
    violation_resolved: "10. Violation resolved",
  } satisfies Record<TrailStepName, string>,
  statusLabel: {
    present: "Present",
    missing: "Missing",
    failed: "Failed",
  } satisfies Record<TrailStepStatus, string>,
  statusGlyph: {
    present: "✓",
    missing: "✕",
    failed: "!",
  } satisfies Record<TrailStepStatus, string>,
} as const;
