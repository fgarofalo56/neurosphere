/**
 * Response shapes of the read-only quarantine admin routes (PRP-79 item 3). A record carries no
 * message body: `payload` is the body-free parsed payload, or null with a hash and size. Only the
 * fields named here are rendered.
 */

/** The closed set of reason codes (services/workers/neurosphere_workers/ingestion/reasons.py). */
export const QUARANTINE_REASONS = [
  "invalid_wire",
  "depth_exceeded",
  "invalid_schema",
  "unsupported_schema_version",
  "body_field_present",
  "cloud_mismatch",
  "retry_budget_exhausted",
] as const;

export type QuarantineReason = (typeof QUARANTINE_REASONS)[number];

export interface QuarantineItem {
  readonly doc_id: string;
  readonly reason: QuarantineReason;
  readonly attempts: number;
  readonly quarantined_at: string;
  readonly source_id: string | null;
  readonly event_id: string | null;
  readonly replayed: boolean;
}

export interface QuarantinePage {
  readonly items: readonly QuarantineItem[];
  readonly next_cursor: string | null;
  readonly truncated: boolean;
}

export interface QuarantineRecord extends QuarantineItem {
  readonly partition_id: string;
  readonly offset: string;
  readonly sequence_number: number;
  readonly enqueued_time: string;
  readonly customer_id: string | null;
  readonly payload: Record<string, unknown> | readonly unknown[] | null;
  readonly payload_sha256: string | null;
  readonly payload_bytes: number | null;
}
