import { makeStyles, tokens } from "@fluentui/react-components";
import { useQuery } from "@tanstack/react-query";
import type { ReactElement, ReactNode } from "react";
import { Link } from "react-router";
import { useApiClient } from "../../../../api/index.js";
import { NO_DOMAINS_MESSAGE, useSelectedDomain } from "../../../../app/domain";
import { useRoles } from "../../../../auth/useRoles";
import {
  EmptyStateWithNext,
  KpiCard,
  LoadingState,
  PageTemplate,
  Panel,
  Sparkline,
  StatusPill,
  TimeSeriesChart,
  formatCurrency,
  type StatusTone,
} from "../../../../design-system";
import { toChartSeries } from "../../../dashboards/chartData";
import { SyntheticPricesPill } from "../../../dashboards/components";
import { COST_DASHBOARD_PATH } from "../../../dashboards/paths";
import { isUnpriced, seriesUsesSyntheticPrices } from "../../../dashboards/prices";
import { syntheticLabel } from "../../../dashboards/strings";
import { UnpricedNotice } from "../../../dashboards/UnpricedNotice";
import type { Series } from "../../../dashboards/types";
import { REVIEW_PATH } from "../../../review/paths";
import { ACTIONS_PATH } from "../../../actions/paths";
import { REPORTS_LIST_ROUTE } from "../../../reports/paths";
import { SOURCE_STATUS_KEY } from "../../../source-status/hooks";
import { CONNECTORS_HREF, SOURCE_LABELS, SOURCE_STATUS_PATH } from "../../../source-status/strings";
import type {
  SourceState,
  SourceStatusEntry,
  SourceStatusResponse,
} from "../../../source-status/types";
import {
  countText,
  tilesForRoles,
  useAwaitingTile,
  useCostTile,
  useMapTile,
  useReportsTile,
  useReviewTile,
  type AwaitingState,
  type MapCoverageResponse,
  type PagedList,
} from "../../data";
import { useAttentionItems } from "../attention";
import { ConsoleFirstRun } from "./ConsoleFirstRun";
import {
  SOURCE_STATE_WORDS,
  isFirstRun,
  percentText,
  seriesLabel,
  seriesValues,
  spendChange,
} from "./consoleData";

const SUMMARY = "What needs attention, what it costs and where the data comes from.";
const HELP =
  "Counts with a plus sign have more on the next page. Spend is shown per currency and basis, never added together.";

const useStyles = makeStyles({
  strip: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
    columnGap: tokens.spacingHorizontalS,
    rowGap: tokens.spacingVerticalS,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 360px), 1fr))",
    columnGap: tokens.spacingHorizontalS,
    rowGap: tokens.spacingVerticalS,
  },
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalS },
  list: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexDirection: "column",
  },
  row: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalXS,
    paddingBlock: tokens.spacingVerticalS,
    borderTop: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  rowTitle: { fontWeight: tokens.fontWeightSemibold, minWidth: 0, overflowWrap: "anywhere" },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  link: {
    display: "inline-block",
    minHeight: "24px",
    paddingBlock: "4px",
    overflowWrap: "anywhere",
  },
  actionLink: {
    display: "inline-block",
    minHeight: "24px",
    paddingBlock: "4px",
    paddingInline: tokens.spacingHorizontalM,
    borderRadius: tokens.borderRadiusMedium,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke1}`,
    textDecorationLine: "none",
    whiteSpace: "nowrap",
  },
});

/** A query's state as a KPI tile state. A missing value is "no-data", never 0 or "unknown". */
function tileState(q: { isPending: boolean; isError: boolean }): "loading" | "error" | "value" {
  if (q.isError) return "error";
  return q.isPending ? "loading" : "value";
}

function withDomainQuery(path: string, domainId: string): string {
  return `${path}?${new URLSearchParams({ domain_id: domainId }).toString()}`;
}

// ---- KPI strip --------------------------------------------------------------------------------

function costValue(series: Series): string | undefined {
  const total = series.total;
  if (total.status !== "known" || total.value === null) return undefined;
  return series.currency === null
    ? String(total.value)
    : formatCurrency(total.value, series.currency);
}

function CostKpis(): ReactElement {
  const { domainId } = useSelectedDomain();
  const q = useCostTile({ domainId });
  const next = { label: "Connect billing", to: CONNECTORS_HREF };
  const rows = (q.data?.series ?? []).filter((s) => s.unit === "currency");
  if (q.data === undefined || rows.length === 0) {
    return (
      <KpiCard
        label="Spend, last 7 days"
        state={q.data === undefined ? tileState(q) : "no-data"}
        next={next}
        onRetry={() => void q.refetch()}
        testId="kpi-cost"
      />
    );
  }
  const priced = rows.filter((s) => !isUnpriced(s));
  return (
    <>
      {priced.map((series) => {
        const values = seriesValues(series);
        const label = syntheticLabel(
          `Spend, last 7 days (${seriesLabel(series)})`,
          seriesUsesSyntheticPrices(series),
        );
        const value = costValue(series);
        return (
          <KpiCard
            key={series.key}
            label={label}
            {...(value === undefined ? { state: "no-data" as const } : { value })}
            next={next}
            testId="kpi-cost"
            sparkline={
              values.length > 0 ? (
                <Sparkline
                  values={values}
                  label={`${label}, daily`}
                  kind={series.kind}
                  unit="currency"
                  currency={series.currency}
                  width={120}
                  height={22}
                />
              ) : undefined
            }
          />
        );
      })}
      {priced.length < rows.length ? <UnpricedNotice /> : null}
    </>
  );
}

function ListKpi({
  label,
  q,
  testId,
  next,
}: {
  readonly label: string;
  readonly q: {
    isPending: boolean;
    isError: boolean;
    data: PagedList<unknown> | undefined;
    refetch: () => Promise<unknown>;
  };
  readonly testId: string;
  readonly next: { readonly label: string; readonly to: string };
}): ReactElement {
  return (
    <KpiCard
      label={label}
      {...(q.data === undefined ? { state: tileState(q) } : { value: countText(q.data) })}
      next={next}
      onRetry={() => void q.refetch()}
      testId={testId}
    />
  );
}

function ReviewKpi(): ReactElement {
  const { domainId } = useSelectedDomain();
  const q = useReviewTile({ domainId });
  return (
    <ListKpi
      label="Pending review"
      q={q}
      testId="kpi-review"
      next={{ label: "Open review queue", to: withDomainQuery(REVIEW_PATH, domainId) }}
    />
  );
}

const AWAITING_LABELS: Readonly<Record<AwaitingState, string>> = {
  awaiting_approval: "Awaiting approval",
  awaiting_confirmation: "Awaiting confirmation",
};

function AwaitingKpi({ state }: { readonly state: AwaitingState }): ReactElement {
  const { domainId } = useSelectedDomain();
  const q = useAwaitingTile({ domainId, state });
  return (
    <ListKpi
      label={AWAITING_LABELS[state]}
      q={q}
      testId={`kpi-${state}`}
      next={{ label: "Open actions", to: withDomainQuery(ACTIONS_PATH, domainId) }}
    />
  );
}

const COVERAGE_WORDS: Readonly<Record<MapCoverageResponse["coverage"]["state"], string>> = {
  complete: "Complete",
  partial: "Partial",
  delayed: "Delayed",
  unknown: "",
};

function CoverageKpi(): ReactElement {
  const { domainId } = useSelectedDomain();
  const q = useMapTile({ domainId });
  const coverage = q.data?.coverage;
  const word = coverage === undefined ? "" : COVERAGE_WORDS[coverage.state];
  return (
    <KpiCard
      label="Map coverage"
      {...(coverage === undefined
        ? { state: tileState(q) }
        : word === ""
          ? { state: "no-data" as const }
          : { value: word })}
      next={{ label: "Connect a source", to: CONNECTORS_HREF }}
      onRetry={() => void q.refetch()}
      testId="kpi-map"
    />
  );
}

function ReportsKpi(): ReactElement {
  const { domainId } = useSelectedDomain();
  const q = useReportsTile({ domainId });
  return (
    <ListKpi
      label="Reports"
      q={q}
      testId="kpi-reports"
      next={{ label: "Open reports", to: withDomainQuery(`/${REPORTS_LIST_ROUTE}`, domainId) }}
    />
  );
}

function KpiStrip(): ReactElement {
  const styles = useStyles();
  const { roles } = useRoles();
  const tiles = tilesForRoles(roles);
  return (
    <div className={styles.strip} data-testid="console-kpi-strip">
      {tiles.includes("cost") ? <CostKpis /> : null}
      {tiles.includes("review") ? <ReviewKpi /> : null}
      {tiles.includes("awaiting") ? (
        <>
          <AwaitingKpi state="awaiting_approval" />
          <AwaitingKpi state="awaiting_confirmation" />
        </>
      ) : null}
      {tiles.includes("map") ? <CoverageKpi /> : null}
      {tiles.includes("reports") ? <ReportsKpi /> : null}
    </div>
  );
}

// ---- Panels -----------------------------------------------------------------------------------

function DailySpend({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const q = useCostTile({ domainId });
  const rows = (q.data?.series ?? []).filter((s) => s.unit === "currency");
  let body: ReactNode;
  if (q.isError) {
    body = (
      <EmptyStateWithNext
        title="Spend could not be loaded"
        next={{ label: "Open the cost dashboard", to: COST_DASHBOARD_PATH }}
      />
    );
  } else if (q.data === undefined) {
    body = <LoadingState label="Loading daily spend" rows={3} variant="card" />;
  } else if (rows.length === 0) {
    body = (
      <EmptyStateWithNext
        title="No spend yet"
        next={{ label: "Connect cost and billing", to: CONNECTORS_HREF }}
      />
    );
  } else {
    body = (
      <div className={styles.stack}>
        {rows.some(isUnpriced) ? <UnpricedNotice /> : null}
        {rows
          .filter((s) => !isUnpriced(s))
          .map((s) => (
            <TimeSeriesChart
              key={s.key}
              series={[toChartSeries(s)]}
              variant="area"
              height={180}
              ariaLabel={syntheticLabel(
                `Daily spend, ${seriesLabel(s)}`,
                seriesUsesSyntheticPrices(s),
              )}
              legend={false}
            />
          ))}
        {rows.some(seriesUsesSyntheticPrices) ? <SyntheticPricesPill /> : null}
      </div>
    );
  }
  return (
    <Panel
      title="Daily spend"
      testId="console-daily-spend"
      actions={
        <Link className={styles.link} to={withDomainQuery(COST_DASHBOARD_PATH, domainId)}>
          Open cost dashboard
        </Link>
      }
    >
      {body}
    </Panel>
  );
}

function NeedsAttention({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const attention = useAttentionItems(domainId);
  const count = attention.items.length;
  const note = attention.loading
    ? undefined
    : `${count.toString()} ${count === 1 ? "item" : "items"}`;
  return (
    <Panel
      title="Needs attention"
      testId="console-attention"
      {...(note === undefined ? {} : { note })}
    >
      {attention.unavailable > 0 ? (
        <p className={styles.muted} role="status" data-testid="attention-unavailable">
          {`${attention.unavailable.toString()} of ${attention.reads.toString()} checks could not be loaded.`}
        </p>
      ) : null}
      {attention.loading && count === 0 ? (
        <LoadingState label="Loading what needs attention" rows={2} />
      ) : count === 0 ? (
        <EmptyStateWithNext
          title="Nothing needs attention"
          nextText="Items appear here when something needs a decision."
        />
      ) : (
        <ul className={styles.list}>
          {attention.items.map((item) => (
            <li key={item.id} className={styles.row} data-testid="attention-item">
              <span className={styles.rowTitle}>{item.title}</span>
              <Link className={styles.actionLink} to={item.action.to}>
                {item.action.label}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

const SOURCE_TONES: Readonly<Record<SourceState, StatusTone>> = {
  connected: "success",
  connected_no_data: "info",
  failing: "danger",
  not_connected: "neutral",
};

function useSourcesRead() {
  const client = useApiClient();
  // The shared read behind useSourceStatus and the attention items: same key, one request.
  return useQuery<SourceStatusResponse>({
    queryKey: [SOURCE_STATUS_KEY],
    queryFn: ({ signal }) =>
      client.get<SourceStatusResponse>(SOURCE_STATUS_PATH, undefined, signal),
    staleTime: 60_000,
  });
}

function SourcesPanel(): ReactElement {
  const styles = useStyles();
  const q = useSourcesRead();
  const body: Partial<SourceStatusResponse> | undefined = q.data;
  const sources: readonly SourceStatusEntry[] | undefined = Array.isArray(body?.sources)
    ? body.sources
    : undefined;
  return (
    <Panel
      title="Sources"
      testId="console-sources"
      actions={
        <Link className={styles.link} to={CONNECTORS_HREF}>
          Manage sources
        </Link>
      }
    >
      {q.isError ? (
        <EmptyStateWithNext
          title="Sources could not be loaded"
          next={{ label: "Open Connectors", to: CONNECTORS_HREF }}
        />
      ) : sources === undefined ? (
        <LoadingState label="Loading sources" rows={3} />
      ) : (
        <ul className={styles.list}>
          {sources.map((s) => (
            <li key={s.source} className={styles.row} data-testid="source-row">
              <span className={styles.rowTitle}>{SOURCE_LABELS[s.source]}</span>
              <StatusPill label={SOURCE_STATE_WORDS[s.state]} tone={SOURCE_TONES[s.state]} />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function CostChanges({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const q = useCostTile({ domainId });
  const rows = (q.data?.series ?? []).filter((s) => s.unit === "currency");
  return (
    <Panel title="Cost changes" note="Last 3 days against the 3 before" testId="console-changes">
      {q.isError ? (
        <EmptyStateWithNext
          title="Cost changes could not be loaded"
          next={{ label: "Open the cost dashboard", to: COST_DASHBOARD_PATH }}
        />
      ) : q.data === undefined ? (
        <LoadingState label="Loading cost changes" rows={2} />
      ) : (
        (() => {
          const changes = rows
            .map((s) => ({ series: s, change: spendChange(s) }))
            .filter((r) => r.change !== null);
          if (changes.length === 0) {
            return (
              <EmptyStateWithNext
                title="Not enough history yet"
                next={{ label: "Open the cost dashboard", to: COST_DASHBOARD_PATH }}
              />
            );
          }
          return (
            <ul className={styles.list}>
              {changes.map(({ series, change }) => (
                <li key={series.key} className={styles.row} data-testid="change-row">
                  <span className={styles.rowTitle}>{seriesLabel(series)}</span>
                  <span>
                    {change === null || series.currency === null
                      ? null
                      : `${formatCurrency(change.recent, series.currency)} (${percentText(change.percent)})`}
                  </span>
                </li>
              ))}
            </ul>
          );
        })()
      )}
    </Panel>
  );
}

function RecentActivity({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const q = useReportsTile({ domainId });
  const reportsLink = withDomainQuery(`/${REPORTS_LIST_ROUTE}`, domainId);
  return (
    <Panel
      title="Recent activity"
      note="Reports"
      testId="console-activity"
      actions={
        <Link className={styles.link} to={reportsLink}>
          Open reports
        </Link>
      }
    >
      {q.isError ? (
        <EmptyStateWithNext
          title="Activity could not be loaded"
          next={{ label: "Open reports", to: reportsLink }}
        />
      ) : q.data === undefined ? (
        <LoadingState label="Loading recent activity" rows={3} />
      ) : q.data.items.length === 0 ? (
        <EmptyStateWithNext
          title="No reports yet"
          next={{ label: "Open reports", to: reportsLink }}
        />
      ) : (
        <ul className={styles.list}>
          {q.data.items.slice(0, 5).map((r) => (
            <li key={r.id} className={styles.row}>
              <span className={styles.rowTitle}>{r.title}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/**
 * The Console home (PRP-142 item 4): KPI strip with sparklines, daily spend, "Needs attention",
 * sources, cost changes and recent activity, or the first-run state when zero or one source is
 * connected. Composes the reads the overview tiles and source status already make (same query
 * keys, so a request is made once); it adds no request, route or permission.
 */
export function ConsoleHome(): ReactElement {
  const styles = useStyles();
  const { domainId, status } = useSelectedDomain();
  const sourcesQuery = useSourcesRead();
  const body: Partial<SourceStatusResponse> | undefined = sourcesQuery.data;
  const sources: readonly SourceStatusEntry[] | undefined = Array.isArray(body?.sources)
    ? body.sources
    : undefined;

  let content: ReactNode;
  if (domainId === "") {
    content =
      status === "loading" ? (
        <LoadingState label="Loading your domains" rows={2} />
      ) : (
        <EmptyStateWithNext
          title={
            status === "ready" || status === "forbidden" ? NO_DOMAINS_MESSAGE : "Choose a domain"
          }
          next={{ label: "Open Connectors", to: CONNECTORS_HREF }}
        />
      );
  } else if (sourcesQuery.isPending) {
    // Decide first-run versus the full home before any domain read starts.
    content = <LoadingState label="Loading the overview" rows={3} />;
  } else if (sources !== undefined && isFirstRun(sources)) {
    content = <ConsoleFirstRun sources={sources} />;
  } else {
    content = (
      <>
        <KpiStrip />
        <div className={styles.grid}>
          <DailySpend domainId={domainId} />
          <NeedsAttention domainId={domainId} />
        </div>
        <div className={styles.grid}>
          <SourcesPanel />
          <CostChanges domainId={domainId} />
          <RecentActivity domainId={domainId} />
        </div>
      </>
    );
  }

  return (
    <PageTemplate title="Estate overview" summary={SUMMARY} help={HELP} data-testid="console-home">
      {content}
    </PageTemplate>
  );
}
