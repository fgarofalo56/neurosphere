import type { ActionKind, Effect, Outcome, RequestState, WithinPolicy, WorkerMode } from "./types";

export const LIFECYCLE_STRINGS = {
  title: "Holds and data-subject requests",
  summary: "Place legal holds and ask for erasure, pseudonymization or deletion of records.",
  help: "This page only records requests. The lifecycle worker decides and acts, and its mode is an operator setting this page cannot change. A legal hold always wins over a deletion or an expiry.",
  loading: "Loading lifecycle status",
  banner: {
    dryRun:
      "The lifecycle worker is in dry run mode: nothing is deleted. Requests are decided and audited only.",
    execute:
      "The lifecycle worker is in execute mode: a confirmed request deletes or changes data, and deletion cannot be undone.",
    policySet: (version: string | null): string =>
      version === null ? "Retention policy: set." : `Retention policy: set (version ${version}).`,
    policyUnset: "Retention policy: not set, so nothing expires.",
    queue: (n: number): string => `Requests waiting: ${String(n)}`,
    holds: (n: number): string => `Active holds: ${String(n)}`,
  },
  holds: {
    title: "Legal holds",
    place: "Place hold",
    empty: "No legal holds are active.",
    loading: "Loading holds",
    release: "Release",
    headers: {
      id: "Hold id",
      reason: "Reason code",
      selectors: "What it covers",
      subject: "Subject (digest)",
      placed: "Placed",
      actions: "Actions",
    },
    fields: {
      reason: "Reason code",
      targetKind: "Target kind",
      recordId: "Record id",
      subjectId: "Subject id",
      dataClass: "Data class",
    },
    selectorHint: "Fill in at least one of target kind, record id, subject id or data class.",
    noSelector: "A hold needs at least one selector.",
    placeTitle: "Place legal hold",
    effect: "Blocks deletion and expiry of matching records until it is released.",
    releaseTitle: "Release legal hold",
    releaseEffect:
      "Matching records become eligible for deletion and expiry again. Pending requests can then run.",
    releaseConfirm: "Type RELEASE to confirm",
    releaseWord: "RELEASE",
    placed: "Hold placed and read back from the store.",
    released: "Hold released and read back from the store.",
    interactionNote:
      "Interaction content is held by data class interaction_content. Held content can still be exported through the audited interaction export.",
    unscoped: "any",
  },
  requests: {
    title: "Data-subject and deletion requests",
    submit: "New request",
    empty: "No requests have been submitted.",
    loading: "Loading requests",
    headers: {
      action: "Action",
      state: "State",
      mode: "Run kind",
      target: "Target",
      subject: "Subject (digest)",
      outcome: "Outcome",
      submitted: "Submitted",
    },
    fields: {
      action: "Action",
      targetKind: "Target kind",
      container: "Container",
      recordId: "Record id",
      subjectId: "Subject id",
      dryRun: "Dry run (recommended): decide and audit, change nothing",
    },
    dialogTitle: "Submit request",
    dialogTitleReal: "Submit real request",
    dryRunEffect: "A dry run records what would happen. No data changes.",
    realEffect:
      "A real request changes data when the worker is in execute mode. Deletion cannot be undone.",
    typeToConfirm: (word: string): string => `Type ${word} to confirm`,
    deduplicated:
      "An identical request is already waiting, so no new request was created. Its outcome will appear below.",
    recorded: "Request recorded.",
    recordedDryRunWorker: "The worker is in dry run mode, so nothing is deleted.",
    needTarget: "Fill in target kind, container and record id.",
    needSubject: "Fill in the subject id.",
    subjectNote: "The subject id is sent once and is never shown again; the list shows a digest.",
    dataClassNote:
      "Captured interaction content is included: its content blob and index record are handled together.",
    dryRun: "Dry run",
    real: "Real request",
    none: "none",
  },
  residency: {
    title: "Data residency",
    description: "Read only. Regions are set by the deployment, not on this page.",
    policy: {
      unset: "No approved-region list is configured, so domain regions are not checked.",
      enforced: (n: number): string =>
        `Domain creation is limited to ${String(n)} approved region${n === 1 ? "" : "s"}.`,
    },
    headers: { domain: "Domain", region: "Region", within: "Within the approved list" },
    within: {
      true: "Yes",
      false: "No",
      unknown: "Not known",
    } satisfies Record<WithinPolicy, string>,
    contentStore: (account: string): string => `Interaction content store: ${account}`,
    contentStoreRegion:
      "The content store region is not recorded by the capture setting, so it is reported as not known.",
    empty: "No domains are registered.",
    loading: "Loading residency",
  },
  actions: {
    expire: "Expire",
    delete: "Delete",
    pseudonymize: "Pseudonymize",
    erase_subject: "Erase subject",
  } satisfies Record<ActionKind, string>,
  states: {
    pending: "Waiting for the worker",
    queued: "Deferred",
    done: "Done",
  } satisfies Record<RequestState, string>,
  effects: {
    none: "No change was made.",
    deleted: "The record was deleted.",
    pseudonymized: "Identifying fields were removed. The record itself remains.",
    mapping_destroyed: "The subject mapping was destroyed. Records are not deleted by this action.",
    exported: "The record metadata was exported.",
  } satisfies Record<Effect, string>,
  rules: {
    1: "audit records are never changed",
    2: "a legal hold",
    3: "a minimum retention period",
    4: "a data-subject request",
    5: "the maximum retention period",
  } as Readonly<Record<number, string>>,
  statuses: {
    completed: "Completed",
    queued: "Deferred",
    refused: "Refused",
    failed: "Failed",
    not_due: "Not due yet",
  } as Readonly<Record<string, string>>,
  verified: { yes: "Read back and verified", no: "Not verified" },
  modeLabel: { dry_run: "Dry run", execute: "Execute" } satisfies Record<WorkerMode, string>,
} as const;

const S = LIFECYCLE_STRINGS;

/** The outcome in plain words: status, rule, blocker, effect and verification. */
export function outcomeText(outcome: Outcome): string {
  const parts: string[] = [S.statuses[outcome.status] ?? outcome.status];
  if (outcome.dry_run) parts.push("dry run");
  parts.push(`reason ${outcome.reason}`);
  if (outcome.governing_rule !== null) {
    parts.push(
      `decided by ${S.rules[outcome.governing_rule] ?? `rule ${String(outcome.governing_rule)}`}`,
    );
  }
  if (outcome.blocked_by !== null) {
    parts.push(`blocked by ${S.rules[outcome.blocked_by] ?? `rule ${String(outcome.blocked_by)}`}`);
  }
  parts.push(S.effects[outcome.effect]);
  parts.push(outcome.verified ? S.verified.yes : S.verified.no);
  return parts.join(". ") + ".";
}
