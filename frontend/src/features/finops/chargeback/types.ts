/**
 * Response shapes of `GET /api/v1/finops/chargeback/domains/{d}/cost-centers`
 * (services/api finops/chargeback/models.py). Money arrives as a decimal STRING and stays a
 * string until display; unknown is null, never 0.
 */
export type ChargebackMode = "showback" | "chargeback";

export interface CostCenterRow {
  readonly cost_center: string | null;
  readonly unallocated: boolean;
  readonly estimated_amount: string | null;
  readonly estimated_entry_count: number;
  readonly invoiced_amount: string | null;
  readonly invoiced_entry_count: number;
  readonly entry_count: number;
  readonly known_count: number;
  readonly unresolved_count: number;
  readonly unknown_count: number;
  readonly coverage: number | null;
  readonly complete: boolean;
  readonly conflicting_or_missing_count?: number | null;
}

export interface PendingInvoice {
  readonly entry_count: number;
  readonly estimated_entry_count: number;
  readonly estimated_amount: string | null;
  readonly period_open_count: number;
  readonly period_unknown_count: number;
  readonly no_amount_count: number;
}

export interface AgentUsageRow {
  readonly agent_id: string;
  readonly event_count: number;
  readonly input_tokens: number | null;
  readonly output_tokens: number | null;
  readonly cost: null;
}

export interface AgentsTable {
  readonly available: boolean;
  readonly reason: string | null;
  readonly basis: string;
  readonly window_start: string;
  readonly window_end: string;
  readonly rows: readonly AgentUsageRow[];
  readonly truncated: boolean;
}

export interface ChargebackResponse {
  readonly domain_id: string;
  readonly generated_at: string;
  readonly mode: ChargebackMode;
  readonly currency: string;
  readonly basis: string;
  readonly window_start: string;
  readonly window_end: string;
  readonly rows: readonly CostCenterRow[];
  readonly totals: CostCenterRow;
  readonly allocation_coverage: number | null;
  readonly pending_invoice: PendingInvoice | null;
  readonly other_currencies: Readonly<Record<string, number>>;
  readonly unallocated_note: string;
  readonly scanned: number;
  readonly cap: number;
  readonly truncated: boolean;
  readonly complete: boolean;
  readonly agents: AgentsTable;
}
