import type { QuarantineReason } from "./types";

/** One plain-English line per quarantine reason (closed set; the API sends only these codes). */
export const REASON_TEXT: Readonly<Record<QuarantineReason, string>> = {
  invalid_wire: "The message was not valid JSON, or did not have the expected wire shape.",
  depth_exceeded: "The JSON was nested deeper than the service allows.",
  invalid_schema: "The data did not match the telemetry or cost contract.",
  unsupported_schema_version:
    "The message used a schema version or fields this service does not know.",
  body_field_present:
    "A prompt or response field reached the service, which never accepts content.",
  cloud_mismatch: "The message was for a different cloud than this deployment serves.",
  retry_budget_exhausted: "A downstream store kept failing, so the message ran out of retries.",
};

export function reasonText(code: string): string {
  return (
    (REASON_TEXT as Readonly<Record<string, string>>)[code] ??
    "Quarantined for a reason this page does not know."
  );
}

export const QUARANTINE_STRINGS = {
  title: "Quarantine",
  description: "Events the pipeline set aside instead of storing.",
  descriptionHelp:
    "Events the pipeline set aside instead of storing. This page shows each record's own fields only: never a prompt or response body.",
  replayNote:
    "Replay is a command-line action, not a button on this page. An operator replays a record through the same pipeline the normalizer runs.",
  replayTitle: "Replay (operator command)",
  replayCommand: (docId: string): string => `python scripts/replay/replay.py replay --id ${docId}`,
  replayDryRun: (docId: string): string =>
    `python scripts/replay/replay.py replay --id ${docId} --dry-run`,
  replayDryRunHint: "Run the dry run first: it validates the record and writes nothing.",
  listTitle: "Quarantined records",
  reasonsTitle: "What each reason means",
  detailTitle: "Record detail",
  loadingList: "Loading quarantine records",
  loadingRecord: "Loading the record",
  filterReason: "Reason",
  filterDate: "Quarantined on (UTC date)",
  dateHint: "Year-month-day, for example 2026-12-02. Leave empty for every date.",
  dateInvalid: "Enter the date as YYYY-MM-DD.",
  allReasons: "All reasons",
  apply: "Apply filters",
  clear: "Clear filters",
  empty: "No quarantined records.",
  emptyHint: "Nothing matches the filters, or nothing has been set aside.",
  notConfigured: "Quarantine is not set up in this deployment.",
  notConfiguredHint: "The quarantine store is not configured, so there is nothing to read.",
  truncated:
    "The scan stopped at its limit, so more records may exist than are listed. Narrow the filters by reason or date.",
  next: "Next page",
  previous: "Previous page",
  pageLabel: (n: number): string => `Page ${n}`,
  view: "View",
  closeDetail: "Close detail",
  none: "None",
  yes: "Yes",
  no: "No",
  recordNotFound: "That record was not found.",
  payloadTitle: "Payload",
  payloadHashOnly: "The payload was not valid JSON, so only its hash and size are kept.",
  payloadMissing: "No payload is kept for this record.",
  bytes: (n: number): string => `${n} bytes`,
  headers: {
    reason: "Reason",
    quarantinedAt: "Quarantined at",
    source: "Source",
    event: "Event",
    attempts: "Attempts",
    replayed: "Replayed",
    actions: "Actions",
  },
  fields: {
    docId: "Record id",
    reason: "Reason",
    meaning: "Meaning",
    attempts: "Attempts",
    quarantinedAt: "Quarantined at",
    source: "Source id",
    event: "Event id",
    replayed: "Replayed",
    customer: "Customer id",
    partition: "Partition",
    offset: "Offset",
    sequence: "Sequence number",
    enqueued: "Enqueued at",
    sha256: "Payload SHA-256",
    size: "Payload size",
  },
} as const;
