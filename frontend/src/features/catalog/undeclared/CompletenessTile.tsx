import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { LoadingState, Panel } from "../../../design-system";
import { QueryProblem } from "../explorerParts";
import { CATALOG_UNDECLARED_ROUTE } from "../paths";
import { useCompleteness } from "./hooks";
import { COMPLETENESS_STRINGS as S } from "./strings";
import type { CompletenessMetric } from "./types";

const useStyles = makeStyles({
  list: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
    margin: 0,
  },
  value: { fontSize: tokens.fontSizeHero700, fontWeight: tokens.fontWeightSemibold, margin: 0 },
});

type MetricKey = keyof typeof S.labels;
const KEYS: readonly MetricKey[] = ["owner", "version_label", "capability_tags", "all_three"];

/** Percent text; a null ratio (no agents scanned) is "not enough data", never 0 or 100. */
export function ratioText(metric: CompletenessMetric): string {
  return metric.ratio === null ? S.noAgents : `${String(Math.round(metric.ratio * 100))}%`;
}

export function reasonText(reason: string | null): string {
  if (reason === null) return S.unknownReason;
  return S.reasons[reason] ?? reason.replace(/_/g, " ");
}

function Metric(props: {
  readonly id: MetricKey;
  readonly metric: CompletenessMetric;
  readonly total: number;
}): ReactElement {
  const styles = useStyles();
  const { id, metric, total } = props;
  return (
    <div data-testid={`completeness-${id}`}>
      <dt>{S.labels[id]}</dt>
      <dd>
        {metric.status === "unavailable" ? (
          <span data-testid={`completeness-${id}-unavailable`}>
            {S.unavailable(reasonText(metric.reason))}
          </span>
        ) : (
          <>
            <p className={styles.value} data-testid={`completeness-${id}-ratio`}>
              {ratioText(metric)}
            </p>
            {metric.count === null ? null : <span>{S.count(metric.count, total)}</span>}
          </>
        )}
      </dd>
    </div>
  );
}

/** Explorer tile: what share of registered agents carries an owner, version label and tags. */
export function CompletenessTile(): ReactElement {
  const styles = useStyles();
  const query = useCompleteness({});
  let body: ReactElement;
  if (query.isError) {
    body = (
      <QueryProblem error={query.error} title={S.failed} onRetry={() => void query.refetch()} />
    );
  } else if (query.data === undefined) {
    body = (
      <div aria-busy="true" data-testid="completeness-loading">
        <LoadingState label={S.loading} rows={2} />
      </div>
    );
  } else {
    const data = query.data;
    body = (
      <>
        <p data-testid="completeness-total">{S.total(data.total)}</p>
        {data.truncated ? (
          <p role="status" data-testid="completeness-truncated">
            {S.truncated(data.max_scan_pages)}
          </p>
        ) : null}
        <dl className={styles.list}>
          {KEYS.map((key) => (
            <Metric key={key} id={key} metric={data.metrics[key]} total={data.total} />
          ))}
        </dl>
      </>
    );
  }
  return (
    <Panel title={S.title} testId="completeness-tile">
      <p data-testid="completeness-note">{S.intro}</p>
      {body}
      <Link to={`/${CATALOG_UNDECLARED_ROUTE}`} data-testid="completeness-undeclared-link">
        {S.openUndeclared}
      </Link>
    </Panel>
  );
}
