/**
 * Every visible string of the AI system register (PRP-127). Wording rule (owner decision GD-15):
 * a tier is the customer's recorded determination, so the console only ever says it was recorded
 * by a person on a date. It never says what a system is, and never states a legal class or any
 * regulatory standing. tests/security/authz/test_risk_register.py scans this file.
 */

export const TIER_LABELS: Readonly<Record<string, string>> = {
  prohibited: "Prohibited",
  high: "High",
  limited: "Limited",
  minimal: "Minimal",
  not_determined: "Not determined",
};

export const STATE_LABELS: Readonly<Record<string, string>> = {
  draft: "Draft",
  registered: "Registered",
  retired: "Retired",
};

export const ASSESSMENT_STATUS_LABELS: Readonly<Record<string, string>> = {
  draft: "Draft",
  in_review: "In review",
  approved: "Approved by a reviewer",
  rejected: "Returned by a reviewer",
  superseded: "Replaced by a later version",
};

export const ANSWER_LABELS: Readonly<Record<string, string>> = {
  yes: "Yes",
  no: "No",
  unknown: "Unknown",
  not_applicable: "Not applicable",
};

export function labelOf(labels: Readonly<Record<string, string>>, key: string): string {
  return labels[key] ?? key;
}

/** A pseudonymous person id, shortened for display (the full id is in the title attribute). */
export function personLabel(personId: string): string {
  const last = personId.split(":").pop() ?? personId;
  return last.length > 14 ? `${last.slice(0, 12)}…` : last;
}

export function dayOf(timestamp: string): string {
  return timestamp.slice(0, 10);
}

/** The ONE rendering of a tier: who recorded it and when. */
export function recordedText(tier: string, personId: string, timestamp: string): string {
  return `Recorded as ${labelOf(TIER_LABELS, tier)} by ${personLabel(personId)} on ${dayOf(timestamp)}`;
}

export const STRINGS = {
  navLabel: "AI system register",
  pageTitle: "AI system register",
  pageSummary:
    "Your organization's register of AI systems, the risk tier a person recorded for each, and its reviewed impact assessments.",
  domainRequired: "Pick a domain to see its AI systems.",
  domainNext: "Use the domain switcher at the top of the page.",
  notEnabled: "The AI system register",
  noAccess: "the AI system register",
  loadFailed: "The register could not be loaded",
  loading: "Loading the register",
  emptyTitle: "No AI systems are registered in this domain yet",
  emptyBody: "Group the agents and model deployments that serve one purpose into a system.",
  tableLabel: "AI systems",
  columns: {
    system: "System",
    state: "State",
    tier: "Recorded tier",
    members: "Members",
  },
  noTier: "No tier recorded yet",
  choose: "Choose",
  membersCount: (n: number): string => (n === 1 ? "1 member" : `${n} members`),
  truncated: "Only the first systems are listed.",
  create: {
    title: "Add a system",
    id: "System id",
    idHint: "Lowercase letters, digits, dots, dashes and underscores.",
    name: "Name",
    members: "Member ids",
    membersHint:
      "One catalog id per line: agents, agent versions or model deployments you can see in this domain.",
    intendedUse: "Intended use",
    submit: "Add as draft",
    saving: "Saving",
    done: "Added as a draft.",
  },
  system: {
    title: (name: string): string => name,
    summary: "The system's members, the tier a person recorded and its impact assessments.",
    back: "Back to the register",
    missing: "This system is not in the selected domain",
    detailsTitle: "Details",
    idLabel: "System id",
    stateLabel: "State",
    membersLabel: "Members",
    ownersLabel: "Owners",
    noOwners: "No owner named",
    intendedUseLabel: "Intended use (the customer's statement)",
    register: "Register",
    retire: "Retire",
    retireHint:
      "Retiring changes this register entry only; the members stay in the catalog as they are.",
    tierTitle: "Recorded risk tier",
    historyTitle: "Earlier determinations",
    historyLabel: "Determination history",
    historyEmpty: "No determinations yet.",
    columns: { recorded: "Recorded", framework: "Framework", answers: "Answers" },
  },
  questionnaire: {
    title: "Record a determination",
    intro:
      "Answer every question (Unknown is allowed), then choose the tier your organization decided; NeuroSphere stores your choice and does not compute or suggest one.",
    tier: "Tier you are recording",
    submit: "Record determination",
    saved: "Determination recorded.",
    loading: "Loading the questionnaire",
    required: "Required",
  },
  assessments: {
    title: "Impact assessments",
    start: "Start an assessment",
    empty: "No impact assessment yet.",
    versionLabel: (v: number): string => `Version ${v}`,
    authoredBy: (person: string): string => `Written by ${personLabel(person)}`,
    decidedBy: (person: string, at: string | null): string =>
      at === null
        ? `Reviewed by ${personLabel(person)}`
        : `Approved by ${personLabel(person)} on ${dayOf(at)}`,
    reviewReason: "Reviewer's reason",
    narrative: (title: string): string => title,
    controls: "Control ids (comma separated)",
    save: "Save draft",
    submit: "Submit for review",
    saved: "Draft saved.",
    submitted: "Submitted. A reviewer other than the author decides it in the review queue.",
    newVersion: "Start the next version",
    sealedHint: "An approved version cannot change; edits go into the next version.",
  },
} as const;
