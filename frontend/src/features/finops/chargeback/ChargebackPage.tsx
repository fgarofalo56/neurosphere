import {
  Button,
  Field,
  Radio,
  RadioGroup,
  Select,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { useSearchParams } from "react-router";
import { ForbiddenError } from "../../../api/index.js";
import { useDerivedAccess } from "../../../app/derivedAccess";
import { useSelectedDomain } from "../../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  ErrorState,
  LoadingState,
  PageTemplate,
  Panel,
  formatCurrency,
  type DataTableColumn,
} from "../../../design-system";
import { NoAccessState } from "../../governance/shared/states";
import { toNumber } from "../data";
import { saveBlob, useChargeback, useExportChargeback, windowDates } from "./data";
import { CHARGEBACK_STRINGS as S } from "./strings";
import type {
  AgentUsageRow,
  ChargebackMode,
  ChargebackResponse,
  CostCenterRow,
  PendingInvoice,
} from "./types";

const WINDOW_OPTIONS = [30, 90, 180, 366] as const;
const DEFAULT_WINDOW = 30;
const CURRENCY_OPTIONS = ["USD", "EUR", "GBP"] as const;
const DEFAULT_CURRENCY = "USD";
/** Unallocated goes first when it is more than this share of the known amount. */
const UNALLOCATED_FIRST_SHARE = 0.1;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  actions: { display: "flex", columnGap: tokens.spacingHorizontalS, flexWrap: "wrap" },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  dl: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
  },
  dd: { margin: 0 },
});

function pickOption<T extends number>(raw: string | null, options: readonly T[], fallback: T): T {
  const n = Number(raw);
  return options.find((o) => o === n) ?? fallback;
}

/** Money text: unknown is the word "unknown", never 0; "none" when no entry has that basis. */
export function amountText(amount: string | null, entries: number, currency: string): string {
  const n = toNumber(amount);
  if (n !== null) return formatCurrency(n, currency);
  return entries === 0 ? "none" : S.unknown;
}

function percent(ratio: number): string {
  return new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 }).format(
    ratio,
  );
}

function EntityId({ id }: { readonly id: string }): ReactElement {
  return (
    <span data-slot="entity-id" style={{ fontFamily: "monospace", overflowWrap: "anywhere" }}>
      {id}
    </span>
  );
}

/** Rows in display order: the unallocated row first when it is a large share of the known amount. */
export function orderRows(data: ChargebackResponse): readonly CostCenterRow[] {
  const coverage = data.allocation_coverage;
  const heavy = coverage !== null && 1 - coverage > UNALLOCATED_FIRST_SHARE;
  if (!heavy) return data.rows;
  return [...data.rows.filter((r) => r.unallocated), ...data.rows.filter((r) => !r.unallocated)];
}

function Totals({ data }: { readonly data: ChargebackResponse }): ReactElement {
  const styles = useStyles();
  const t = data.totals;
  const coverage =
    data.allocation_coverage === null
      ? S.coverage.none
      : S.coverage.value(percent(data.allocation_coverage));
  const entries = S.totals.coverageOf(t.known_count, t.entry_count);
  return (
    <Panel title={S.totals.title} landmark="region">
      <dl className={styles.dl} data-testid="chargeback-totals">
        <dt>{S.totals.estimated}</dt>
        <dd className={styles.dd}>
          {amountText(t.estimated_amount, t.estimated_entry_count, data.currency)} ({entries};{" "}
          {t.complete ? S.complete : S.incomplete})
        </dd>
        <dt>{S.totals.invoiced}</dt>
        <dd className={styles.dd}>
          {amountText(t.invoiced_amount, t.invoiced_entry_count, data.currency)} ({entries};{" "}
          {t.complete ? S.complete : S.incomplete})
        </dd>
        <dt>{S.coverage.label}</dt>
        <dd className={styles.dd} data-testid="allocation-coverage">
          {coverage}
        </dd>
      </dl>
      <p className={styles.muted}>{S.neverSummed}</p>
      {data.truncated ? (
        <p role="status" data-testid="chargeback-truncated">
          {S.truncated(data.scanned, data.cap)}
        </p>
      ) : null}
      {Object.keys(data.other_currencies).length > 0 ? (
        <p className={styles.muted} data-testid="other-currencies">
          {S.otherCurrencies(
            Object.entries(data.other_currencies)
              .map(([c, n]) => `${c} (${n})`)
              .join(", "),
          )}
        </p>
      ) : null}
    </Panel>
  );
}

function RowsTable({ data }: { readonly data: ChargebackResponse }): ReactElement {
  const styles = useStyles();
  const rows = orderRows(data);
  const cur = data.currency;
  const columns: DataTableColumn<CostCenterRow>[] = [
    {
      key: "cost_center",
      header: S.table.costCenter,
      render: (r) =>
        r.unallocated ? (
          <span>
            {S.table.unallocated}
            {r.conflicting_or_missing_count === null || r.conflicting_or_missing_count === undefined
              ? ""
              : ` (${r.conflicting_or_missing_count})`}
          </span>
        ) : (
          <span>{r.cost_center}</span>
        ),
    },
    {
      key: "estimated",
      header: S.table.estimated,
      render: (r) => amountText(r.estimated_amount, r.estimated_entry_count, cur),
    },
    {
      key: "invoiced",
      header: S.table.invoiced,
      render: (r) => amountText(r.invoiced_amount, r.invoiced_entry_count, cur),
    },
    { key: "entries", header: S.table.entries, render: (r) => String(r.entry_count) },
    {
      key: "unknown",
      header: S.table.unknown,
      render: (r) => String(r.unresolved_count + r.unknown_count),
    },
    {
      key: "coverage",
      header: S.table.coverage,
      render: (r) => (r.coverage === null ? S.unknown : percent(r.coverage)),
    },
    {
      key: "state",
      header: S.table.state,
      render: (r) => (r.complete ? S.complete : S.incomplete),
    },
  ];
  return (
    <Panel title={S.table.label} landmark="region">
      {rows.length > 0 && rows[0]?.unallocated === true && data.rows.length > 1 ? (
        <p className={styles.muted} data-testid="unallocated-first">
          {S.table.unallocatedFirst}
        </p>
      ) : null}
      <DataTable
        label={S.table.label}
        columns={columns}
        rows={rows}
        getRowId={(r) => (r.unallocated ? "unallocated" : `cc:${r.cost_center ?? ""}`)}
        getRowProps={() => ({ "data-testid": "cost-center-row" })}
      />
    </Panel>
  );
}

function Pending({
  pending,
  currency,
}: {
  readonly pending: PendingInvoice;
  readonly currency: string;
}): ReactElement {
  const styles = useStyles();
  return (
    <Panel title={S.pending.title} landmark="region">
      <p data-testid="pending-invoice">{S.pending.body(pending.entry_count)}</p>
      <dl className={styles.dl}>
        <dt>{S.pending.estimated}</dt>
        <dd className={styles.dd}>
          {pending.estimated_entry_count} (
          {amountText(pending.estimated_amount, pending.estimated_entry_count, currency)})
        </dd>
        <dt>{S.pending.open}</dt>
        <dd className={styles.dd}>{pending.period_open_count}</dd>
        <dt>{S.pending.unknownPeriod}</dt>
        <dd className={styles.dd}>{pending.period_unknown_count}</dd>
        <dt>{S.pending.noAmount}</dt>
        <dd className={styles.dd}>{pending.no_amount_count}</dd>
      </dl>
    </Panel>
  );
}

function AgentsPanel({ data }: { readonly data: ChargebackResponse }): ReactElement {
  const styles = useStyles();
  const agents = data.agents;
  const tokenText = (n: number | null): string => (n === null ? S.unknown : String(n));
  const columns: DataTableColumn<AgentUsageRow>[] = [
    { key: "agent", header: S.agents.agent, render: (r) => <EntityId id={r.agent_id} /> },
    { key: "events", header: S.agents.events, render: (r) => String(r.event_count) },
    { key: "in", header: S.agents.inputTokens, render: (r) => tokenText(r.input_tokens) },
    { key: "out", header: S.agents.outputTokens, render: (r) => tokenText(r.output_tokens) },
    { key: "cost", header: S.agents.cost, render: () => S.agents.costNone },
  ];
  return (
    <Panel title={S.agents.title} landmark="region">
      <p className={styles.muted} data-testid="agents-basis">
        {agents.basis}
      </p>
      {!agents.available ? (
        <p role="status" data-testid="agents-unavailable">
          {S.agents.unavailable} ({agents.reason ?? S.unknown}).
        </p>
      ) : agents.rows.length === 0 ? (
        <p data-testid="agents-empty">{S.agents.empty}</p>
      ) : (
        <DataTable
          label={S.agents.label}
          columns={columns}
          rows={agents.rows}
          getRowId={(r) => r.agent_id}
          getRowProps={() => ({ "data-testid": "agent-row" })}
        />
      )}
      {agents.truncated ? (
        <p className={styles.muted}>{S.truncated(agents.rows.length, 50)}</p>
      ) : null}
    </Panel>
  );
}

function ExportButtons({
  params,
}: {
  readonly params: {
    readonly domainId: string;
    readonly from: string;
    readonly to: string;
    readonly currency: string;
    readonly mode: ChargebackMode;
  };
}): ReactElement {
  const styles = useStyles();
  const exporter = useExportChargeback();
  const [done, setDone] = useState(false);
  const run = async (format: "csv" | "json"): Promise<void> => {
    setDone(false);
    try {
      saveBlob(await exporter.mutateAsync({ ...params, format }));
      setDone(true);
    } catch {
      // Shown below from the mutation state.
    }
  };
  return (
    <div>
      <div className={styles.actions}>
        <Button
          data-testid="export-csv"
          disabled={exporter.isPending}
          onClick={() => void run("csv")}
        >
          {S.actions.exportCsv}
        </Button>
        <Button
          data-testid="export-json"
          disabled={exporter.isPending}
          onClick={() => void run("json")}
        >
          {S.actions.exportJson}
        </Button>
      </div>
      {exporter.isError ? (
        <p role="alert" data-testid="export-error">
          {exporter.error.message}
        </p>
      ) : null}
      {done ? (
        <p role="status" className={styles.muted} data-testid="export-done">
          {S.actions.exportDone}
        </p>
      ) : null}
    </div>
  );
}

function Body({
  domainId,
  from,
  to,
  currency,
  mode,
}: {
  readonly domainId: string;
  readonly from: string;
  readonly to: string;
  readonly currency: string;
  readonly mode: ChargebackMode;
}): ReactElement {
  const styles = useStyles();
  const access = useDerivedAccess();
  const params = { domainId, from, to, currency, mode } as const;
  const query = useChargeback(params);
  if (query.isError) {
    const error = query.error;
    if (error instanceof ForbiddenError) {
      return <NoAccessState what={S.noAccess} correlationId={error.correlationId} />;
    }
    return (
      <div data-testid="error-state">
        <ErrorState
          title={S.failedTitle}
          message={`${S.failedBody}${error.correlationId !== "" ? ` (reference ${error.correlationId})` : ""}`}
          onRetry={() => void query.refetch()}
        />
      </div>
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={S.loading} rows={4} />
      </div>
    );
  }
  const data = query.data;
  return (
    <div className={styles.stack} data-testid="chargeback-body">
      <Totals data={data} />
      {data.pending_invoice === null ? null : (
        <Pending pending={data.pending_invoice} currency={data.currency} />
      )}
      <RowsTable data={data} />
      {access.permissions.has("data.export") ? <ExportButtons params={params} /> : null}
      <AgentsPanel data={data} />
      <p className={styles.muted} data-testid="chargeback-basis">
        {S.basisTitle}: {data.basis}
      </p>
    </div>
  );
}

export function ChargebackPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const [params, setParams] = useSearchParams();
  const days = pickOption(params.get("days"), WINDOW_OPTIONS, DEFAULT_WINDOW);
  const rawCurrency = params.get("currency") ?? DEFAULT_CURRENCY;
  const currency = CURRENCY_OPTIONS.find((c) => c === rawCurrency) ?? DEFAULT_CURRENCY;
  const mode: ChargebackMode = params.get("mode") === "chargeback" ? "chargeback" : "showback";
  const { from, to } = windowDates(new Date(), days);

  const update = (key: string, value: string): void => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  return (
    <PageTemplate
      title={S.pageTitle}
      summary={S.pageSummary}
      help={<p>{S.neverSummed}</p>}
      helpLabel={S.helpLabel}
      toolbarLabel={S.toolbarLabel}
      toolbar={
        <>
          <Field label={S.mode} hint={S.modeHelp[mode]}>
            <RadioGroup
              layout="horizontal"
              value={mode}
              onChange={(_e, d) => update("mode", d.value)}
            >
              <Radio value="showback" label={S.modes.showback} />
              <Radio value="chargeback" label={S.modes.chargeback} />
            </RadioGroup>
          </Field>
          <Field label={S.window}>
            <Select value={String(days)} onChange={(_e, d) => update("days", d.value)}>
              {WINDOW_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={S.currency}>
            <Select value={currency} onChange={(_e, d) => update("currency", d.value)}>
              {CURRENCY_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </Select>
          </Field>
        </>
      }
    >
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext
            title={S.domainRequiredTitle}
            description={S.domainRequired}
            next={{ label: S.domainRequiredNext, to: "/" }}
          />
        </div>
      ) : (
        <Body domainId={domainId} from={from} to={to} currency={currency} mode={mode} />
      )}
    </PageTemplate>
  );
}
