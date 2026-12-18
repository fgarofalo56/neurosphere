import {
  Button,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Field,
  Input,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { changeErrorText } from "../shared/AdminStates";
import { showAmount } from "./decimal";
import { useBudgetStatuses, useProposeCutoff, type BudgetStatusView } from "./hooks";

export const STATUS_STRINGS = {
  heading: "Budget status",
  loading: "Loading budget status",
  unavailable: "Budget status is not available right now.",
  empty: "No budgets can be evaluated yet.",
  truncated: "More budgets exist than are shown here.",
  spent: "Spent",
  limit: "Limit",
  coverage: "Ledger coverage",
  lowerBound: "at least",
  thresholds: "Thresholds",
  projection: "Projection",
  projectionOver: "above the limit",
  projectionWithin: "within the limit",
  notEvaluable: "Not evaluable",
  noData: "No spend recorded in this period",
  cutoffReached: "Cut-off threshold reached",
  propose: "Propose cap change",
  advisory:
    "On Government the gateway is advisory only: a proposal is recorded but nothing is applied.",
  honesty:
    "A budget is money and a grant cap is tokens. No conversion between them is assumed. You choose the percentage the cap is reduced by, and a second person must approve the change before anything is applied.",
  dialog: {
    title: "Propose a cap change",
    grant: "Grant id",
    percent: "Reduce every limit by (percent)",
    submit: "Draft proposal",
    cancel: "Cancel",
    done: "Proposal drafted. Nothing is applied until it is approved.",
    invalid: "Enter a grant id and a whole percentage from 1 to 95.",
  },
} as const;

const GRANT = /^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:grant:[A-Za-z0-9._/=-]{1,200}$/;

function stateText(s: BudgetStatusView): string {
  if (s.state === "not_evaluable") {
    return `${STATUS_STRINGS.notEvaluable}: ${s.reason ?? "unknown reason"}`;
  }
  if (s.state === "no_data") return STATUS_STRINGS.noData;
  const pct = s.percent ?? "unknown";
  const prefix = s.lower_bound ? `${STATUS_STRINGS.lowerBound} ` : "";
  return `${prefix}${pct}% of the limit${s.cutoff_crossed ? `. ${STATUS_STRINGS.cutoffReached}` : ""}`;
}

function idempotencyKey(budgetId: string): string {
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : String(Date.now());
  return `cutoff-${budgetId}-${random}`.slice(0, 128);
}

function ProposeDialog(props: {
  readonly status: BudgetStatusView;
  readonly onClose: () => void;
}): ReactElement {
  const propose = useProposeCutoff();
  const [grant, setGrant] = useState("");
  const [percent, setPercent] = useState("20");
  const pct = Number(percent);
  const valid = GRANT.test(grant.trim()) && Number.isInteger(pct) && pct >= 1 && pct <= 95;
  return (
    <Dialog open onOpenChange={(_e, d) => (d.open ? undefined : props.onClose())}>
      <DialogSurface data-testid="cutoff-dialog">
        <DialogBody>
          <DialogTitle>{`${STATUS_STRINGS.dialog.title}: ${props.status.budget_id}`}</DialogTitle>
          <DialogContent>
            <p>{STATUS_STRINGS.honesty}</p>
            {props.status.gateway_advisory_only ? <p>{STATUS_STRINGS.advisory}</p> : null}
            <Field label={STATUS_STRINGS.dialog.grant} required>
              <Input value={grant} onChange={(_e, d) => setGrant(d.value)} />
            </Field>
            <Field
              label={STATUS_STRINGS.dialog.percent}
              required
              validationState={valid || grant === "" ? "none" : "error"}
              validationMessage={valid || grant === "" ? undefined : STATUS_STRINGS.dialog.invalid}
            >
              <Input value={percent} onChange={(_e, d) => setPercent(d.value)} />
            </Field>
            {propose.isError ? (
              <div role="alert" data-testid="cutoff-error">
                {changeErrorText(propose.error)}
              </div>
            ) : null}
            {propose.isSuccess ? (
              <div role="status" data-testid="cutoff-done">
                {STATUS_STRINGS.dialog.done}
              </div>
            ) : null}
          </DialogContent>
          <DialogActions>
            <Button appearance="secondary" onClick={props.onClose}>
              {STATUS_STRINGS.dialog.cancel}
            </Button>
            <Button
              appearance="primary"
              disabled={!valid || propose.isPending || propose.isSuccess}
              onClick={() =>
                propose.mutate({
                  budgetId: props.status.budget_id,
                  body: {
                    grant_id: grant.trim(),
                    reduction_percent: pct,
                    idempotency_key: idempotencyKey(props.status.budget_id),
                  },
                })
              }
            >
              {STATUS_STRINGS.dialog.submit}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function StatusRow(props: {
  readonly status: BudgetStatusView;
  readonly onPropose: (s: BudgetStatusView) => void;
}): ReactElement {
  const s = props.status;
  const pct = s.percent === null ? 0 : Math.min(Number(s.percent), 100);
  return (
    <li data-testid="budget-status-row" style={{ marginBottom: 16 }}>
      <strong>{s.budget_id}</strong>
      <div data-testid="budget-status-text">{stateText(s)}</div>
      {s.state === "ok" ? (
        <>
          <progress
            max={100}
            value={Number.isFinite(pct) ? pct : 0}
            aria-label={`${s.budget_id} spend against its limit`}
          />
          <div>
            {STATUS_STRINGS.spent}: {s.lower_bound ? `${STATUS_STRINGS.lowerBound} ` : ""}
            {showAmount(s.spent)} {s.currency}. {STATUS_STRINGS.limit}: {showAmount(s.limit)}{" "}
            {s.currency} ({s.period}).
          </div>
          <div>
            {STATUS_STRINGS.thresholds}: {s.thresholds.join(", ")}%. Crossed:{" "}
            {s.crossed.length === 0 ? "none" : `${s.crossed.join(", ")}%`}.
          </div>
          {s.coverage === null ? null : (
            <div>
              {STATUS_STRINGS.coverage}: {Math.round(s.coverage * 100)}%
            </div>
          )}
          {s.projected === null ? null : (
            <div data-testid="budget-projection">
              {s.projection_label ?? STATUS_STRINGS.projection}: {showAmount(s.projected)}{" "}
              {s.currency} ({s.projection_days_of_data ?? 0} days of data),{" "}
              {s.projected_exceeds_limit
                ? STATUS_STRINGS.projectionOver
                : STATUS_STRINGS.projectionWithin}
              .
            </div>
          )}
        </>
      ) : null}
      {s.cutoff_crossed && s.can_propose ? (
        <Button size="small" onClick={() => props.onPropose(s)}>
          {`${STATUS_STRINGS.propose}: ${s.budget_id}`}
        </Button>
      ) : null}
    </li>
  );
}

export function BudgetStatusPanel(): ReactElement | null {
  const query = useBudgetStatuses();
  const [target, setTarget] = useState<BudgetStatusView | null>(null);
  if (query.isPending) return null;
  if (query.isError) {
    return (
      <p role="status" data-testid="budget-status-unavailable">
        {STATUS_STRINGS.unavailable}
      </p>
    );
  }
  const page = query.data.data;
  return (
    <section aria-labelledby="budget-status-heading" data-testid="budget-status">
      <h2 id="budget-status-heading">{STATUS_STRINGS.heading}</h2>
      {page.items.length === 0 ? (
        <p data-testid="budget-status-empty">{STATUS_STRINGS.empty}</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {page.items.map((s) => (
            <StatusRow key={s.budget_id} status={s} onPropose={setTarget} />
          ))}
        </ul>
      )}
      {page.truncated ? <p>{STATUS_STRINGS.truncated}</p> : null}
      {target === null ? null : <ProposeDialog status={target} onClose={() => setTarget(null)} />}
    </section>
  );
}
