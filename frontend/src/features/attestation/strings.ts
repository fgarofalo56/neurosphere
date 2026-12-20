/**
 * Every visible string of the attestation pages (PRP-130). Status is always written out as a word
 * next to any colour. A statement records that a person said something on a date; nothing here
 * says an agent is compliant, certified or authorized.
 */

export const STATUS_LABELS: Readonly<Record<string, string>> = {
  pending: "Pending",
  attested: "Attested",
  overdue: "Overdue",
  waived: "Waived (gap recorded)",
};

export const CAMPAIGN_STATUS_LABELS: Readonly<Record<string, string>> = {
  draft: "Draft",
  active: "Active",
  closed: "Closed",
};

export const KIND_LABELS: Readonly<Record<string, string>> = {
  owner_recertification: "Owner recertification",
  agent_attestation: "Agent attestation",
};

export const STATEMENT_LABELS: Readonly<Record<string, string>> = {
  still_owned: "I still own this",
  still_needed: "It is still needed",
  config_reviewed: "I reviewed its configuration",
  retire_requested: "Request retirement (opens a review)",
};

/** The statements an obligation kind accepts (the API refuses the rest). */
export const KIND_STATEMENTS: Readonly<Record<string, readonly string[]>> = {
  owner_recertification: ["still_owned", "retire_requested"],
  agent_attestation: ["still_owned", "still_needed", "config_reviewed", "retire_requested"],
};

export function labelOf(labels: Readonly<Record<string, string>>, key: string): string {
  return labels[key] ?? key;
}

export const STRINGS = {
  navLabel: "Attestations",
  campaignsNavLabel: "Attestation campaigns",
  mineTitle: "My attestations",
  mineSummary: "Statements you are asked to make about the agents and owner records you own.",
  campaignsTitle: "Attestation campaigns",
  campaignsSummary:
    "Campaigns that ask the accountable person of each agent or owner record for a statement.",
  detailTitle: "Attestation campaign",
  detailSummary: "One campaign with its schedule, the state of every obligation and its evidence.",
  domainRequired: "Select a domain",
  domainNext: "Choose a domain in the switcher to see its attestations.",
  loading: "Loading attestations",
  loadFailed: "Attestations could not be loaded",
  notEnabled: "Attestations",
  noAccess: "attestations",
  missingCampaign: "No campaign was named.",
  mineEmptyTitle: "Nothing to attest",
  mineEmptyBody: "No attestation is waiting for you in this domain.",
  mineEmptyNext: "Campaigns appear here when a steward starts one for something you own.",
  campaignsEmptyTitle: "No campaigns",
  campaignsEmptyBody: "No attestation campaign exists in this domain.",
  campaignsEmptyNext: "Create a campaign to ask owners for a statement.",
  obligationsEmpty: "No obligations have been created for this campaign yet.",
  tableLabel: "Attestations",
  campaignTableLabel: "Campaigns",
  obligationsTableLabel: "Obligations",
  columns: {
    subject: "Subject",
    kind: "Kind",
    due: "Due",
    status: "Status",
    statement: "Statement",
    actions: "Actions",
    campaign: "Campaign",
    cadence: "Cadence",
    first: "First due",
    cycle: "Cycle",
  },
  attest: "Attest",
  correct: "Correct",
  statementLabel: "Statement",
  confirm: "Record statement",
  confirmCorrect: "Record correction",
  cancel: "Cancel",
  working: "Saving",
  sealedNote:
    "An attested record never changes. A correction is a new record that names the earlier one.",
  curatorNote: "You can attest for this subject as a curator of the domain.",
  create: {
    title: "New campaign",
    id: "Campaign id",
    idHint: "Lowercase letters, digits, dots, dashes",
    name: "Title",
    kind: "Kind",
    due: "First due date (YYYY-MM-DD)",
    cadence: "Repeat every (days, optional)",
    offsets: "Reminders (days before, comma separated)",
    escalation: "Escalate after (days overdue)",
    submit: "Create campaign",
    saving: "Creating",
    done: "Campaign created as a draft.",
  },
  activate: "Activate",
  close: "Close",
  facts: {
    kind: "Kind",
    status: "Status",
    first: "First due",
    cadence: "Cadence",
    reminders: "Reminders",
    escalation: "Escalation",
    tags: "Tags",
  },
  noCadence: "Once",
  everyDays: (n: number) => `Every ${n} days`,
  daysBefore: (list: readonly number[]) =>
    list.length === 0 ? "None" : `${list.join(", ")} days before`,
  daysAfter: (n: number) => `${n} days after the due date`,
  countsTitle: "Obligations by status",
  evidenceTitle: "Evidence record",
  evidenceNote: "Counts and ids with a digest; no names and no verdict.",
  evidenceDigest: "Digest",
  truncated: "Only the first obligations are shown.",
  back: "All campaigns",
  mineLink: "My attestations",
  campaignsLink: "Attestation campaigns",
  readOnly: "You can read this campaign; changing it needs a domain steward or admin.",
} as const;
