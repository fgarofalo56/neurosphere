/**
 * Response shapes of `GET /api/v1/metrics/product/...` (services/api metrics/product/models.py and
 * packages/core product_metrics/blocks.py). A block is a measurement: numerator, denominator,
 * window, source and a "how measured" text, with the original PRD figure as a target. It has no
 * pass or fail field. People are never named; counts under the group size arrive as null.
 */
export type BlockStatus = "measured" | "insufficient_data" | "unavailable" | "not_measurable";

export interface WeekPoint {
  readonly week: string;
  readonly window_start: string;
  readonly window_end: string;
  readonly active_users: number | null;
  readonly sample_count: number | null;
  readonly median_ms: number | null;
  readonly p95_ms: number | null;
  readonly outcomes: Readonly<Record<string, number>> | null;
  readonly suppressed: boolean;
}

export interface PartPoint {
  readonly label: string;
  readonly status: BlockStatus;
  readonly numerator: number | null;
  readonly denominator: number | null;
  readonly reason: string | null;
  readonly basis: string | null;
}

export interface Comparison {
  readonly status: BlockStatus;
  readonly reason: string;
  readonly text: string;
}

export interface MeasurementBlock {
  readonly key: string;
  readonly label: string;
  readonly status: BlockStatus;
  readonly reason: string | null;
  readonly numerator: number | null;
  readonly denominator: number | null;
  readonly value: number | null;
  readonly window_start: string | null;
  readonly window_end: string | null;
  readonly source: string;
  readonly basis: string;
  readonly target: string;
  readonly data_origin: "synthetic" | "real";
  readonly weeks: readonly WeekPoint[];
  readonly parts: readonly PartPoint[];
  readonly partial: boolean;
  readonly comparison: Comparison | null;
}

export interface DomainProductMetrics {
  readonly domain_id: string;
  readonly generated_at: string;
  readonly blocks: readonly MeasurementBlock[];
}

export interface CustomerProductMetrics {
  readonly generated_at: string;
  readonly min_group: number;
  readonly blocks: readonly MeasurementBlock[];
}
