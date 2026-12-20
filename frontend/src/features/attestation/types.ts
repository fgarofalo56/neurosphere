/**
 * Response shapes of the attestation API (services/api/neurosphere_api/catalog/attestation/
 * models.py). Records carry ids, codes and times; a statement is a code, never free text.
 */
export interface CampaignView {
  readonly campaign_id: string;
  readonly domain_id: string;
  readonly title: string;
  readonly attestation_kind: string;
  readonly tags: readonly string[];
  readonly first_due_at: string;
  readonly cadence_days: number | null;
  readonly reminder_offsets_days: readonly number[];
  readonly escalation_days: number;
  readonly valid_for_days: number;
  readonly status: "draft" | "active" | "closed";
  readonly version: number;
  readonly created_at: string;
  readonly updated_at: string;
  readonly activated_at: string | null;
  readonly closed_at: string | null;
  readonly etag: string;
}

export interface CampaignList {
  readonly available: boolean;
  readonly unavailable_reason?: string | null;
  readonly items: readonly CampaignView[];
  readonly truncated: boolean;
}

export interface ObligationView {
  readonly attestation_id: string;
  readonly canonical_id: string;
  readonly campaign_id: string | null;
  readonly domain_id: string;
  readonly subject_id: string;
  readonly attestation_kind: string;
  readonly cycle: number;
  readonly status: "pending" | "attested" | "overdue" | "waived";
  readonly statement_code: string | null;
  readonly due_at: string;
  readonly attested_by: string | null;
  readonly attested_at: string | null;
  readonly evidence_ids: readonly string[];
  readonly corrects: string | null;
  readonly overdue_at: string | null;
  readonly waived_at: string | null;
  readonly review_item_id: string | null;
  readonly review_state: string | null;
  readonly is_mine: boolean;
  readonly curator_attests: boolean;
  readonly owner_count: number;
  readonly etag: string;
}

export interface ObligationList {
  readonly available: boolean;
  readonly unavailable_reason?: string | null;
  readonly items: readonly ObligationView[];
  readonly truncated: boolean;
}

export interface EvidenceView {
  readonly campaign_id: string;
  readonly counts: Readonly<Record<string, number>>;
  readonly total: number;
  readonly truncated: boolean;
  readonly generated_at: string;
  readonly sha256: string;
}

export interface CampaignBody {
  readonly campaign_id: string;
  readonly title: string;
  readonly attestation_kind: string;
  readonly first_due_at: string;
  readonly cadence_days: number | null;
  readonly reminder_offsets_days: readonly number[];
  readonly escalation_days: number;
}

export interface AttestBody {
  readonly statement_code: string;
  readonly correct: boolean;
}
