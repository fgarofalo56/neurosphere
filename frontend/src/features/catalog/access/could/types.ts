/**
 * Hand-mirrored from services/api/neurosphere_api/catalog/access/could/models.py (wire contract,
 * PRP-119 item 4). Rows are entitlements NeuroSphere collected, never a complete list of who
 * could reach the data.
 */

import type { LabelCoverage } from "../../../admin/labels/types";
import type { AccessAssetView, SensitivityCategoryName } from "../types";

export type CouldAccessLevel = "read" | "write" | "admin";
export type CouldPlane = "control" | "data" | "any";
export type CouldReason = "max_assets" | "max_rows" | "max_edges" | "timeout_ms";

export interface CouldBody {
  readonly asset_ids?: readonly string[];
  readonly sensitivity_categories?: readonly SensitivityCategoryName[];
  readonly classifications?: readonly string[];
  readonly domain_ids?: readonly string[];
  readonly min_access: CouldAccessLevel;
  readonly plane: CouldPlane;
  readonly include_unassessed: boolean;
}

export interface CouldRowView {
  readonly asset_id: string;
  readonly asset_name: string;
  readonly sensitivity_source: string | null;
  readonly subject_id: string;
  readonly subject_type: string;
  readonly subject_name: string;
  readonly subject_domain_id: string | null;
  readonly identity_id: string;
  readonly identity_name: string;
  readonly identity_kind: string;
  readonly identity_collection: string;
  readonly runs_as_edge_id: string;
  readonly entitled_to_edge_id: string;
  readonly grant_kind: string;
  readonly role_or_permission: string;
  readonly access: CouldAccessLevel;
  readonly plane: "control" | "data";
  readonly scope_ref: string | null;
  readonly source: string;
  readonly first_observed: string;
  readonly last_observed: string;
  /** True or false when observed reads or writes were checked, null when unknown. */
  readonly did: boolean | null;
  readonly did_modes: readonly string[];
  readonly evidence_ids: readonly string[];
}

export interface CouldCoverage {
  readonly state: "partial" | "not_collected";
  readonly identities_by_state: Readonly<Record<string, number>>;
  readonly subjects_without_identity: number | null;
  readonly subjects_checked: number;
  readonly subjects_check_truncated: boolean;
  readonly planes_collected: readonly string[];
  readonly oldest_collected_at: string | null;
  readonly newest_collected_at: string | null;
  readonly data_plane_statement: string;
}

export interface CouldResponse {
  readonly rows: readonly CouldRowView[];
  readonly assets: readonly AccessAssetView[];
  readonly unassessed_assets: readonly AccessAssetView[] | null;
  readonly unassessed_count: number | null;
  readonly truncated: boolean;
  readonly truncated_reason: CouldReason | null;
  readonly assets_scanned: number;
  readonly bound: {
    readonly max_assets: number;
    readonly max_rows: number;
    readonly timeout_ms: number;
  };
  readonly coverage: CouldCoverage;
  readonly label_coverage?: LabelCoverage | null;
}
