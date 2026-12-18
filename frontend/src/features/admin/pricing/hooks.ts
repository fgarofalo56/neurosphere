import { useAdminGet, useEtagMutation } from "../shared/transport";
import { pricingPaths } from "../sources/apiPaths";

export const PRICE_SHEETS_KEY = "admin-price-sheets";
export const BUDGETS_KEY = "admin-budgets";

export interface PriceSheetView {
  readonly snapshot_id: string;
  readonly source: string;
  readonly source_url: string;
  readonly retrieval_date: string;
  readonly effective_date: string;
  readonly currency: string;
  readonly clouds: readonly string[];
  readonly synthetic: boolean;
  readonly content_hash: string;
  readonly row_count: number;
  readonly notes: string;
}
export interface PriceSheetPage {
  readonly items: readonly PriceSheetView[];
}
export interface CoverageView {
  readonly snapshot_id: string;
  readonly rows: number;
  readonly models_priced: number;
  readonly models_incomplete: readonly {
    readonly provider: string;
    readonly model: string;
    readonly model_version: string | null;
    readonly missing: readonly string[];
  }[];
  readonly rows_without_token_meter: number;
  readonly warnings: readonly string[];
}
export interface PriceSheetUploadView {
  readonly sheet: PriceSheetView;
  readonly coverage: CoverageView;
  readonly created: boolean;
}
export interface PriceSheetBody {
  readonly schema_version: "1.0.0";
  readonly snapshot_id: string;
  readonly source: string;
  readonly source_url: string;
  readonly retrieval_date: string;
  readonly effective_date: string;
  readonly currency: string;
  readonly clouds: readonly string[];
  readonly synthetic: boolean;
  readonly notes: string;
  readonly rows: readonly Record<string, unknown>[];
}

export interface BudgetView {
  readonly budget_id: string;
  readonly domain_id: string;
  readonly period: "monthly" | "quarterly" | "annual";
  readonly amount: string;
  readonly currency: string;
  readonly thresholds_percent: readonly number[];
  readonly tags_filter: Readonly<Record<string, string>> | null;
  readonly status: string;
  readonly version: number;
  readonly updated_at: string;
  readonly updated_by: string;
}
export interface BudgetPage {
  readonly items: readonly BudgetView[];
}
export interface BudgetBody {
  readonly schema_version: "1.0.0";
  readonly budget_id: string;
  readonly domain_id: string;
  readonly period: string;
  readonly amount: string;
  readonly currency: string;
  readonly thresholds_percent: readonly number[];
}

export function usePriceSheets() {
  return useAdminGet<PriceSheetPage>(PRICE_SHEETS_KEY, { path: pricingPaths.priceSheets() });
}

export function useUploadPriceSheet() {
  return useEtagMutation<PriceSheetBody, PriceSheetUploadView>((body) => ({
    method: "POST",
    path: pricingPaths.priceSheets(),
    body,
  }));
}

export function useBudgets() {
  return useAdminGet<BudgetPage>(BUDGETS_KEY, {
    path: pricingPaths.budgets(),
    query: { include_retired: false, limit: 200 },
  });
}

export function useReadBudget() {
  return useEtagMutation<string, BudgetView>((id) => ({
    method: "GET",
    path: pricingPaths.budget(id),
  }));
}

export function useCreateBudget() {
  return useEtagMutation<BudgetBody, BudgetView>((body) => ({
    method: "POST",
    path: pricingPaths.budgets(),
    body,
  }));
}

export function useReplaceBudget() {
  return useEtagMutation<
    { readonly body: BudgetBody; readonly etag: string | undefined },
    BudgetView
  >((v) => ({
    method: "PUT",
    path: pricingPaths.budget(v.body.budget_id),
    body: v.body,
    ifMatch: v.etag,
  }));
}

export function useRetireBudget() {
  return useEtagMutation<
    { readonly budgetId: string; readonly etag: string | undefined },
    BudgetView
  >((v) => ({ method: "DELETE", path: pricingPaths.budget(v.budgetId), ifMatch: v.etag }));
}

export const BUDGET_STATUS_KEY = "finops-budget-status";
const FINOPS_BUDGETS_API = "/api/v1/finops/budgets";

/** PRP-115: one budget's evaluation (`GET /api/v1/finops/budgets`). Money is a decimal string. */
export interface BudgetStatusView {
  readonly budget_id: string;
  readonly domain_id: string;
  readonly period: string;
  readonly currency: string;
  readonly limit: string;
  readonly state: "ok" | "no_data" | "not_evaluable";
  readonly reason: string | null;
  readonly spent: string | null;
  readonly lower_bound: boolean;
  readonly percent: string | null;
  readonly coverage: number | null;
  readonly crossed: readonly number[];
  readonly thresholds: readonly number[];
  readonly cutoff_threshold: number | null;
  readonly cutoff_crossed: boolean;
  readonly projected: string | null;
  readonly projection_label: string | null;
  readonly projection_days_of_data: number | null;
  readonly projected_exceeds_limit: boolean;
  readonly can_propose: boolean;
  readonly gateway_advisory_only: boolean;
  readonly cloud: string;
}
export interface BudgetStatusPage {
  readonly items: readonly BudgetStatusView[];
  readonly next_cursor: string | null;
  readonly truncated: boolean;
}
export interface CutoffProposalBody {
  readonly grant_id: string;
  readonly reduction_percent: number;
  readonly idempotency_key: string;
}
export interface CutoffProposalView {
  readonly intent: { readonly intent_id: string; readonly state: string };
}

export function useBudgetStatuses() {
  return useAdminGet<BudgetStatusPage>(BUDGET_STATUS_KEY, {
    path: FINOPS_BUDGETS_API,
    query: { limit: 100 },
  });
}

export function useProposeCutoff() {
  return useEtagMutation<
    { readonly budgetId: string; readonly body: CutoffProposalBody },
    CutoffProposalView
  >((v) => ({
    method: "POST",
    path: `${FINOPS_BUDGETS_API}/${encodeURIComponent(v.budgetId)}/cutoff-proposal`,
    body: v.body,
  }));
}
