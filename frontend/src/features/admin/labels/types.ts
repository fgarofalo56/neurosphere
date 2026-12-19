/** Wire types of the customer label routes (PRP-120 item 5). */

export const LABEL_STATES = ["connected", "partial", "not_connected"] as const;
export type LabelState = (typeof LABEL_STATES)[number];

export const SENSITIVITY_CATEGORIES = [
  "pii",
  "phi",
  "cui",
  "pci",
  "financial",
  "biometric",
  "credentials",
  "export_controlled",
  "legal_privileged",
  "other",
] as const;
export type SensitivityCategory = (typeof SENSITIVITY_CATEGORIES)[number];

export const CLASSIFICATIONS = ["public", "internal", "confidential", "restricted"] as const;
export type Classification = (typeof CLASSIFICATIONS)[number];

export const LABEL_SYSTEMS = ["purview", "unity_catalog", "manual"] as const;
export type LabelSystem = (typeof LABEL_SYSTEMS)[number];

export type LabelKind = "sensitivity_label" | "classification" | "tag";

export interface SystemStatus {
  readonly system: string;
  readonly state: LabelState;
  readonly reason: string | null;
  readonly assets_matched: number;
  readonly assets_in_scope: number;
  readonly unmapped_labels: number;
  readonly last_success: string | null;
  readonly limitations: readonly string[];
  readonly end_of_support: string | null;
}

/** The coverage block of the status route and of the access query answer. */
export interface LabelCoverage {
  readonly state: LabelState;
  readonly systems: readonly SystemStatus[];
}

export interface LabelStatus extends LabelCoverage {
  readonly truncated: boolean;
}

export interface MappingEntry {
  readonly label_kind: LabelKind;
  readonly label_id: string;
  readonly sensitivity_categories: readonly SensitivityCategory[];
  readonly classification?: Classification | null;
}

export interface MappingView {
  readonly mapping_id: string;
  readonly domain_id: string;
  readonly system: LabelSystem;
  readonly version: number;
  readonly etag: string;
  readonly entries: readonly MappingEntry[];
  readonly updated_at: string | null;
}

export interface MappingList {
  readonly items: readonly MappingView[];
}

export interface UnmappedLabel {
  readonly system: string;
  readonly label_kind: LabelKind;
  readonly label_id: string;
  readonly label_name: string;
  readonly assets: number;
}

export interface UnmappedList {
  readonly items: readonly UnmappedLabel[];
  readonly truncated: boolean;
}

/** One customer label recorded on a grounding source by a label connector (PRP-110 contract). */
export interface ExternalLabelView {
  readonly system: string;
  readonly label_kind: LabelKind;
  readonly label_id: string;
  readonly label_name: string;
  readonly source_asset_ref?: string;
  readonly observed_at?: string;
}

/** The label-related fields a grounding source entity carries. */
export interface GroundingSourceLabelFields {
  readonly sensitivity_categories?: readonly string[] | null;
  readonly classification?: string | null;
  readonly external_labels?: readonly ExternalLabelView[] | null;
}
