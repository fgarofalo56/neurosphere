import { UNKNOWN } from "./strings";

/**
 * Strings of the policies list and the policy page (PRP-106 item 2). Shared words (unknown,
 * forbidden, "no editor in this version") live in `strings.ts`. Nothing here says a policy is
 * published or applied: the page repeats the status the server returned.
 */
export const POLICY_STRINGS = {
  workspace: "Governance policy",

  list: {
    title: "Policies",
    description:
      "Each policy of the selected domain, written as one sentence, with its status and how many rules it has.",
    domainRequired: "Select a domain to list its policies.",
    domainNext: "Choose a domain in the header, then this list fills in.",
    technical: "Policy id:",
    ruleKind: "Rule kind:",
    tableLabel: "Policies",
    newPolicy: "New policy",
    loadMore: "Load more policies",
    loadFailed: "Could not load policies",
    empty: "This domain has no governance policies yet.",
    unavailableTitle: "Policy engine not available",
    unavailable:
      "The governance policy engine is not enabled in this deployment, so policies cannot be shown.",
    columns: {
      policy: "Policy",
      status: "Status",
      mode: "Mode",
      severity: "Severity",
      rules: "Rules",
      version: "Current version",
    },
    versionText: (version: number | null | undefined): string =>
      version === null || version === undefined ? UNKNOWN : `v${version}`,
  },

  page: {
    title: "Policy",
    description: "One policy: what each rule says, its versions, and where it is enforced.",
    domainRequired: "Select a domain and a policy to see it.",
    domainNext: "Choose a domain in the header, then open a policy from the list.",
    policyRequired: "No policy was chosen. Open one from the policies list.",
    backToList: "Back to policies",
    loadFailed: "Could not load this policy",
    notFound: "This policy was not found in the selected domain.",
    versionSwitcher: "Version shown",
    editDraft: "Edit draft",
    summaryHeading: "Summary",
    rulesHeading: "Rules",
    versionsHeading: "Versions",
    bindingsHeading: "Enforcement bindings",
    actionsHeading: "Publish and retire",
    facts: {
      name: "Name",
      policyId: "Policy id",
      status: "Status",
      mode: "Mode",
      severity: "Severity",
      version: "Version",
      digest: "Digest",
      published: "Published at",
    },
  },

  rules: {
    none: "This version has no rules.",
    kind: "Kind",
    ruleId: "Rule id",
    severity: "Severity",
    appliesTo: "Applies to",
    params: "Parameters",
    noParams: "No parameters set.",
    appliesToAll: "Not restricted: applies to everything in the domain.",
    unknownKindNote: (kind: string): string => `Rule kind ${kind} is read-only here.`,
    unavailableWarning: (kind: string, reason: string | null): string =>
      `The evaluator for ${kind} is not available${reason === null ? "" : ` (${reason})`}. This rule is not evaluated and a policy with it cannot be published.`,
  },

  versions: {
    tableLabel: "Versions of this policy",
    columns: { version: "Version", status: "Status", rules: "Rules", open: "Open" },
    open: (version: number): string => `Open v${version}`,
    current: "shown",
    compareHeading: "Compare two versions",
    compareFrom: "Compare from",
    compareTo: "Compare to",
    compareNeedTwo: "A diff needs at least two versions.",
    compareSame: "Choose two different versions to compare.",
    versionOption: (version: number, status: string): string => `v${version} (${status})`,
  },

  diff: {
    heading: (from: number, to: number): string => `Changes from v${from} to v${to}`,
    identical: "The two versions have the same rules, mode and severity.",
    added: "Added rules",
    removed: "Removed rules",
    changed: "Changed rules",
    none: "none",
    modeChange: "Mode",
    severityChange: "Severity",
    kindChange: "Kind",
    ruleSeverityChange: "Rule severity",
    appliesToChange: "Applies to",
    paramChange: "Parameters",
    notSet: "not set",
    from: "from",
    to: "to",
    tableLabel: (rule: string): string => `Changes to rule ${rule}`,
    pathColumn: "Path",
    beforeColumn: "Before",
    afterColumn: "After",
    unchangedCount: (n: number): string => `${n} unchanged rule${n === 1 ? "" : "s"}`,
  },

  bindings: {
    tableLabel: "Enforcement bindings of this policy",
    none: "No enforcement bindings for this policy.",
    noneNext: "Open the actions list to see what enforcement is pending",
    failed: "Could not load the bindings",
    columns: {
      point: "Point",
      target: "Target",
      mode: "Mode",
      state: "State",
      capability: "What this point can do",
    },
    noTarget: "whole domain",
    fallbackNote:
      "Capability statements use the built-in table because the server did not return one.",
  },

  stage: {
    publish: "Publish",
    retire: "Retire",
    publishHint: "Drafts a publish action for this exact version. It does not publish by itself.",
    retireHint: "Drafts a retire action for this exact version. It does not retire by itself.",
    pending: "Sending",
    readOnlyNote: "Only a draft can be published and only a published version can be retired.",
    resultHeading: "Action drafted",
    state: "State",
    kind: "Kind",
    target: "Target",
    version: "Version",
    reason: "Server reason",
    advisoryLabel: "Advisory",
    advisory: "This action is advisory: the server did not execute it.",
    statusLine: (status: string): string =>
      `The policy status is ${status} (as the server reports).`,
    openAction: "Open the action",
    failedHeading: "The server refused this request",
    failedGeneric: "The request failed. The policy was not changed.",
    refusalHeading: "This draft cannot be published yet",
    refusalsLabel: "Publish refusals",
    reasonCode: "Reason code",
    pointer: "At",
    forbidden: "Your role may not publish or retire policies in this domain.",
  },
} as const;

/** Explanations for the reason codes the server sends on a refused publish or retire. */
export const REFUSAL_TEXT: Readonly<Record<string, string>> = {
  rule_kind_unavailable: "A rule kind has no evaluator in this deployment.",
  enforce_requires_mode_change:
    "Enforce mode is set only by an approved mode-change action, never by publishing.",
  policy_not_draft: "Only a draft version can be published.",
  policy_not_published: "Only a published version can be retired.",
};

/** One line for a reason code: the code itself is always shown beside it. */
export function refusalText(reason: string): string {
  return REFUSAL_TEXT[reason] ?? "The server refused this request.";
}
