/**
 * Every visible string of the card pages (PRP-131). Wording rule: a card lists recorded facts and
 * states no verdict. The only sentence that names safety, compliance or certification is the
 * disclaimer, which denies the claim. tests/security/authz/test_cards_and_safety.py scans this file
 * and cards.test.tsx checks it for the banned words.
 */

export const DISCLAIMER =
  "This card lists recorded facts. NeuroSphere does not assess, certify or guarantee safety, compliance or fitness for use.";

export const SOURCE_LABELS: Readonly<Record<string, string>> = {
  catalog: "Catalog",
  evaluation: "Evaluation result",
  safety_evaluation: "Evaluation record",
  policy: "Policy engine",
  risk: "AI system register",
  not_recorded: "Not recorded",
};

export const KIND_LABELS: Readonly<Record<string, string>> = {
  "agent-versions": "Agent version or agent",
  "model-deployments": "Model deployment",
};

export const METHOD_LABELS: Readonly<Record<string, string>> = {
  red_team_manual: "Red team, manual",
  red_team_automated: "Red team, automated",
  benchmark: "Benchmark",
  content_safety_eval: "Content evaluation",
  other: "Other",
};

export const ORIGIN_LABELS: Readonly<Record<string, string>> = {
  imported: "Imported from a tool",
  internal: "From an evaluation result",
};

export function labelOf(labels: Readonly<Record<string, string>>, key: string): string {
  return labels[key] ?? key;
}

export function personLabel(personId: string): string {
  const last = personId.split(":").pop() ?? personId;
  return last.length > 14 ? `${last.slice(0, 12)}…` : last;
}

export function dayOf(timestamp: string): string {
  return timestamp.slice(0, 10);
}

export const STRINGS = {
  navLabel: "Agent and model cards",
  pageTitle: "Agent and model cards",
  pageSummary:
    "A card lists what NeuroSphere has recorded about one agent version or model deployment, and where each fact came from.",
  disclaimer: DISCLAIMER,
  loading: "Loading the card",
  loadFailed: "The card could not be loaded.",
  noAccess: "the card for this subject",
  notEnabled: "Cards",
  domainRequired: "Choose a domain to open a card.",
  domainNext: "Pick a domain in the switcher at the top of the page.",
  subjectRequired: "Enter an agent version, agent or model deployment id to open its card.",
  subjectNext: "Type the id above and choose Open card.",
  notFound: "No card for that id in this domain.",
  form: {
    kind: "Kind",
    subject: "Subject id",
    subjectHint: "A canonical id such as the id shown in the catalog.",
    open: "Open card",
  },
  card: {
    fields: "Recorded facts",
    field: "Field",
    value: "Recorded value",
    source: "Source",
    notRecorded: "Not recorded",
    customerAuthored: "Written by your team",
    template: "Template version",
    hash: "Export hash",
    generated: "Generated",
    scopeNote:
      "Some sources were not readable with your access, so those rows show as not recorded.",
    resolved: "Resolved to the current version of the agent.",
  },
  table: {
    label: "Facts on this card",
  },
  safety: {
    title: "Evaluation records",
    label: "Evaluation records for this subject",
    empty: "No evaluation record is stored for this subject.",
    emptyNext: "A steward can record one with the Record evaluation button.",
    who: "Recorded by",
    when: "Performed",
    method: "Method",
    dataset: "Dataset",
    counts: "Findings (critical, high, medium, low, info)",
    passFlag: "Pass flag",
    evidence: "Evidence pointers",
    notReported: "not reported",
    passTrue: "true as the tool reported",
    passFalse: "false as the tool reported",
    truncated: "More records exist than are shown here.",
    off: "Evaluation records",
  },
  actions: {
    exportJson: "Export JSON",
    exportMarkdown: "Export Markdown",
    exporting: "Exporting",
    exportDone: "Export downloaded. One audit record was written with the hash only.",
    exportFailed: "The export failed.",
  },
  record: {
    open: "Record evaluation",
    title: "Record an evaluation result",
    intro:
      "Record the result of a run made with your own tooling. Counts, tokens and pointers only: no prompts, outputs or findings text.",
    method: "Method",
    performedAt: "Performed at (UTC)",
    performedAtHint: "For example 2026-11-30T10:00:00Z",
    tool: "Tool token",
    toolHint: "Lowercase letters, digits, dot, underscore or hyphen.",
    categories: "Attack category tokens",
    categoriesHint: "Comma separated tokens, at most 32.",
    counts: "Findings by severity",
    countsHint: "Leave a count empty when the tool did not report it.",
    critical: "Critical",
    high: "High",
    medium: "Medium",
    low: "Low",
    info: "Info",
    passed: "Pass flag as the tool reported",
    passedNone: "Not reported",
    passedTrue: "True",
    passedFalse: "False",
    evidence: "Evidence pointers",
    evidenceHint:
      "One per line: an https location, evaluation:<id>, dataset:<id>@<version> or an artifact id. No links with a query string or credentials.",
    datasetId: "Dataset id",
    datasetVersion: "Dataset version",
    artifactHash: "SHA-256 of the report file",
    artifactHint: "Lowercase hex, 64 characters. Leave empty when none.",
    submit: "Save record",
    saving: "Saving",
    cancel: "Cancel",
    done: "Record saved.",
    replay: "This request was already saved; nothing changed.",
    fromEvaluation: "From an evaluation result",
    fromEvaluationHint:
      "Creates a record that points at a stored evaluation result. No score is copied.",
    evaluationId: "Evaluation id",
    fromSubmit: "Create record from evaluation",
  },
} as const;
