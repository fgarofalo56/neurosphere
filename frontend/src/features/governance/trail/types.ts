/** Wire shapes of `GET /api/v1/governance/trail` (`governance/trail/models.py`). */
export type TrailStepName =
  | "registered"
  | "approved"
  | "captured"
  | "classified"
  | "violation_opened"
  | "notified"
  | "fix_proposed"
  | "fix_approved"
  | "fix_verified"
  | "violation_resolved";

export type TrailStepStatus = "present" | "missing" | "failed";

export interface TrailStep {
  readonly step: TrailStepName;
  readonly status: TrailStepStatus;
  /** RFC 3339 instant; null for a missing step. */
  readonly at: string | null;
  readonly audit_ids: readonly string[];
  /** Actor pseudonym, never a principal id. */
  readonly actor: string | null;
  readonly refs: readonly string[];
}

export interface GovernanceTrail {
  readonly violation_id: string;
  readonly domain_id: string;
  readonly steps: readonly TrailStep[];
  readonly complete: boolean;
  readonly chain_verified: boolean;
  readonly truncated: boolean;
}
