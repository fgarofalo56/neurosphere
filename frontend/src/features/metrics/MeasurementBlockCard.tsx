import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { DataTable, Panel, type DataTableColumn } from "../../design-system";
import { METRICS_STRINGS as S } from "./strings";
import type { MeasurementBlock, PartPoint, WeekPoint } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  dl: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
  },
  dd: { margin: 0 },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  status: { fontWeight: tokens.fontWeightSemibold, margin: 0 },
});

function percent(ratio: number): string {
  return new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 }).format(
    ratio,
  );
}

function count(n: number | null): string {
  return n === null ? S.withheld : String(n);
}

function windowText(block: MeasurementBlock): string {
  if (block.window_start === null || block.window_end === null) return S.noValue;
  return `${block.window_start.slice(0, 10)} to ${block.window_end.slice(0, 10)}`;
}

function valueText(block: MeasurementBlock): string {
  return block.value === null ? S.noValue : percent(block.value);
}

function WeeksTable({
  block,
  weeks,
}: {
  readonly block: MeasurementBlock;
  readonly weeks: readonly WeekPoint[];
}): ReactElement {
  const usage = block.weeks.some((w) => w.active_users !== null || w.sample_count === null);
  const columns: DataTableColumn<WeekPoint>[] = [
    { key: "week", header: S.weeks.week, render: (w) => w.week },
    ...(block.key === "copilot_weekly_active_users"
      ? [
          {
            key: "users",
            header: S.weeks.users,
            render: (w: WeekPoint) => (w.suppressed ? S.weeks.suppressed : count(w.active_users)),
          },
        ]
      : [
          {
            key: "samples",
            header: S.weeks.samples,
            render: (w: WeekPoint) =>
              w.suppressed ? S.weeks.suppressedTurns : count(w.sample_count),
          },
          {
            key: "median",
            header: S.weeks.median,
            render: (w: WeekPoint) => (w.suppressed ? S.withheld : count(w.median_ms)),
          },
          {
            key: "p95",
            header: S.weeks.p95,
            render: (w: WeekPoint) => (w.suppressed ? S.withheld : count(w.p95_ms)),
          },
          {
            key: "outcomes",
            header: S.weeks.outcomes,
            render: (w: WeekPoint) =>
              w.outcomes === null
                ? S.withheld
                : Object.entries(w.outcomes)
                    .map(([k, v]) => `${k} ${v}`)
                    .join(", "),
          },
        ]),
  ];
  void usage;
  return (
    <DataTable
      label={`${block.label}: ${S.weeks.label}`}
      columns={columns}
      rows={weeks}
      getRowId={(w) => w.week}
      getRowProps={() => ({ "data-testid": "week-row" })}
    />
  );
}

function PartsTable({ parts }: { readonly parts: readonly PartPoint[] }): ReactElement {
  const columns: DataTableColumn<PartPoint>[] = [
    { key: "field", header: S.parts.field, render: (p) => p.label },
    {
      key: "count",
      header: S.parts.count,
      render: (p) =>
        p.status === "measured" && p.numerator !== null
          ? `${p.numerator} of ${p.denominator ?? 0}`
          : `${S.status[p.status]}${p.reason === null ? "" : ` (${p.reason})`}`,
    },
  ];
  return (
    <DataTable
      label={S.parts.label}
      columns={columns}
      rows={parts}
      getRowId={(p) => p.label}
      getRowProps={() => ({ "data-testid": "part-row" })}
    />
  );
}

/** One measurement. No colour, no icon and no word grades the number; status is plain text. */
export function MeasurementBlockCard({
  block,
}: {
  readonly block: MeasurementBlock;
}): ReactElement {
  const styles = useStyles();
  return (
    <Panel title={block.label} landmark="region" testId={`block-${block.key}`}>
      <div className={styles.stack}>
        <p className={styles.status} data-testid="block-status">
          {S.status[block.status]}
          {block.reason === null ? "" : ` (${block.reason})`}
        </p>
        <dl className={styles.dl}>
          <dt>{S.fields.value}</dt>
          <dd className={styles.dd} data-testid="block-value">
            {valueText(block)}
          </dd>
          <dt>{S.fields.numerator}</dt>
          <dd className={styles.dd} data-testid="block-numerator">
            {block.numerator === null ? S.noValue : block.numerator}
          </dd>
          <dt>{S.fields.denominator}</dt>
          <dd className={styles.dd} data-testid="block-denominator">
            {block.denominator === null ? S.noValue : block.denominator}
          </dd>
          <dt>{S.fields.window}</dt>
          <dd className={styles.dd}>{windowText(block)}</dd>
          <dt>{S.fields.source}</dt>
          <dd className={styles.dd}>{block.source}</dd>
          <dt>{S.fields.target}</dt>
          <dd className={styles.dd} data-testid="block-target">
            {block.target}
          </dd>
          <dt>{S.fields.origin}</dt>
          <dd className={styles.dd} data-testid="block-origin">
            {S.origin[block.data_origin]}
          </dd>
        </dl>
        {block.partial ? <p role="status">{S.partial}</p> : null}
        {block.weeks.length > 0 ? <WeeksTable block={block} weeks={block.weeks} /> : null}
        {block.parts.length > 0 ? <PartsTable parts={block.parts} /> : null}
        {block.comparison === null ? null : (
          <p className={styles.muted} data-testid="block-comparison">
            {S.comparison}: {S.status[block.comparison.status]} ({block.comparison.reason}).{" "}
            {block.comparison.text}
          </p>
        )}
        <details data-testid="block-basis">
          <summary>{S.howMeasured}</summary>
          <p className={styles.muted}>{block.basis}</p>
        </details>
      </div>
    </Panel>
  );
}
