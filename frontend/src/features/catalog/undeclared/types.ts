/** Mirrors services/api/neurosphere_api/catalog/undeclared/models.py. */
export interface UndeclaredAgentView {
  readonly entity_id: string;
  readonly display_name: string;
  readonly domain_id: string;
  readonly discovery_rule: string | null;
  readonly first_seen: string | null;
  readonly last_seen: string | null;
  readonly etag: string;
  readonly version: number;
}

export interface UndeclaredAgentsResponse {
  readonly items: readonly UndeclaredAgentView[];
  readonly total: number;
  readonly truncated: boolean;
  readonly scanned: number;
  readonly max_scan_pages: number;
}

export interface CompletenessMetric {
  readonly status: "available" | "unavailable";
  readonly count: number | null;
  readonly ratio: number | null;
  readonly basis: string;
  readonly reason: string | null;
}

export interface CompletenessResponse {
  readonly total: number;
  readonly metrics: {
    readonly owner: CompletenessMetric;
    readonly version_label: CompletenessMetric;
    readonly capability_tags: CompletenessMetric;
    readonly all_three: CompletenessMetric;
  };
  /** Same value as `metrics.all_three.ratio`. */
  readonly ratio: number | null;
  readonly truncated: boolean;
  readonly scanned: number;
  readonly max_scan_pages: number;
}
