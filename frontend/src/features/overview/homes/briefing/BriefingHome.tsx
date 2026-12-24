import { makeStyles, tokens } from "@fluentui/react-components";
import { useQuery } from "@tanstack/react-query";
import type { CSSProperties, ReactElement, ReactNode } from "react";
import { ForbiddenError, useApiClient } from "../../../../api/index.js";
import { NO_DOMAINS_MESSAGE, useSelectedDomain } from "../../../../app/domain";
import { withDomain } from "../../../../app/navigation";
import {
  EmptyStateWithNext,
  ErrorState,
  KpiCard,
  LoadingState,
  StatusPill,
  TimeSeriesChart,
  formatCurrency,
  formatNumber,
  useUiLayout,
  type ChartSeries,
} from "../../../../design-system";
import { COST_DASHBOARD_PATH } from "../../../dashboards/paths";
import { isUnpriced, seriesUsesSyntheticPrices } from "../../../dashboards/prices";
import { STRINGS as DASHBOARD_STRINGS, syntheticLabel } from "../../../dashboards/strings";
import { UnpricedNotice } from "../../../dashboards/UnpricedNotice";
import type { Series } from "../../../dashboards/types";
import { MAP_PATH } from "../../../map/paths";
import { REVIEW_PATH } from "../../../review/paths";
import { SOURCE_STATUS_KEY, useIsAdmin } from "../../../source-status/hooks";
import {
  CONNECTORS_HREF,
  SOURCE_STATUS_PATH,
  STRINGS as SOURCE_STRINGS,
} from "../../../source-status/strings";
import {
  SOURCE_KEYS,
  type SourceStatusEntry,
  type SourceStatusResponse,
} from "../../../source-status/types";
import { countText, useAwaitingTile, useCostTile, useReviewTile } from "../../data";
import { useAttentionItems, type AttentionItem } from "../attention";
import { BriefingFirstRun } from "./BriefingFirstRun";
import {
  briefingSentence,
  confirmationCaption,
  pluralFor,
  sourcesCaption,
  spendSentence,
  unavailableSentence,
  type SpendPart,
} from "./briefing-sentences";
import { LinkButton } from "./LinkButton";
import { BRIEFING_STRINGS as S } from "./strings";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXXL,
    maxWidth: "1080px",
    marginInline: "auto",
  },
  head: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalS },
  kicker: { margin: 0, color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
  headline: {
    margin: 0,
    maxWidth: "760px",
    fontSize: tokens.fontSizeHero800,
    lineHeight: tokens.lineHeightHero800,
  },
  figures: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: tokens.spacingHorizontalL,
  },
  figure: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalXXS },
  caption: { margin: 0, color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  columns: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
    gap: tokens.spacingHorizontalXXL,
    alignItems: "start",
  },
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  h2: { margin: 0, fontSize: tokens.fontSizeBase500, lineHeight: tokens.lineHeightBase500 },
  list: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexDirection: "column",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusXLarge,
    backgroundColor: tokens.colorNeutralBackground1,
  },
  decision: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    columnGap: tokens.spacingHorizontalL,
    padding: tokens.spacingHorizontalL,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    ":last-child": { borderBottomStyle: "none" },
  },
  decisionText: { display: "flex", flexDirection: "column", rowGap: "4px", minWidth: 0 },
  decisionTitle: { fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  card: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalM,
    padding: tokens.spacingHorizontalL,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusXLarge,
    backgroundColor: tokens.colorNeutralBackground1,
  },
  say: {
    margin: 0,
    fontSize: tokens.fontSizeBase400,
    lineHeight: tokens.lineHeightBase500,
  },
  note: { margin: 0, color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
});

type ReadStatus = "pending" | "error" | "success";

interface SourcesRead {
  readonly status: ReadStatus;
  readonly entries: readonly SourceStatusEntry[];
}

/** The shared source status read (same key as `useSourceStatus` and `useAttentionItems`: one request). */
function useBriefingSources(): SourcesRead {
  const client = useApiClient();
  const query = useQuery<SourceStatusResponse>({
    queryKey: [SOURCE_STATUS_KEY],
    queryFn: ({ signal }) =>
      client.get<SourceStatusResponse>(SOURCE_STATUS_PATH, undefined, signal),
    staleTime: 60_000,
  });
  const body: Partial<SourceStatusResponse> | undefined = query.data;
  // An errored query is refetched when another observer mounts (the attention hook below) and
  // reports "pending" meanwhile; staying on "error" keeps the home from flipping back to loading.
  if (query.isError || (query.data === undefined && query.errorUpdateCount > 0)) {
    return { status: "error", entries: [] };
  }
  if (!Array.isArray(body?.sources)) return { status: "pending", entries: [] };
  return { status: "success", entries: body.sources };
}

function connectedCount(entries: readonly SourceStatusEntry[]): number {
  return entries.filter((e) => e.state !== "not_connected").length;
}

function reportingCount(entries: readonly SourceStatusEntry[]): number {
  return entries.filter((e) => e.state === "connected").length;
}

/** Spend totals per series that has a known total; series are listed, never added. */
function spendParts(rows: readonly Series[]): SpendPart[] {
  const parts: SpendPart[] = [];
  for (const s of rows) {
    if (s.total.status !== "known" || s.total.value === null) continue;
    const amount =
      s.currency === null ? formatNumber(s.total.value) : formatCurrency(s.total.value, s.currency);
    parts.push({
      amount,
      basis: s.kind,
      ...(seriesUsesSyntheticPrices(s) ? { note: DASHBOARD_STRINGS.syntheticPrices } : {}),
    });
  }
  return parts;
}

/** Series of the first currency only: the chart takes one unit and one currency. */
function chartSeries(rows: readonly Series[]): ChartSeries[] {
  const first = rows[0];
  if (first === undefined) return [];
  return rows
    .filter((s) => s.currency === first.currency && s.points.length > 0)
    .map((s) => ({
      key: s.key,
      label: s.label,
      kind: s.kind,
      unit: "currency" as const,
      currency: s.currency,
      points: s.points.map((p) => ({
        t: p.t,
        value: p.value.status === "known" ? p.value.value : null,
        complete: p.value.complete,
      })),
    }));
}

function todayText(): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
  }).format(new Date());
}

function Headline({
  children,
  style,
}: {
  readonly children: ReactNode;
  readonly style: CSSProperties;
}): ReactElement {
  const styles = useStyles();
  return (
    <h1 className={styles.headline} style={style}>
      {children}
    </h1>
  );
}

function DecisionItem({ item }: { readonly item: AttentionItem }): ReactElement {
  const styles = useStyles();
  const serious = item.kind === "source_failing";
  return (
    <li className={styles.decision} data-testid={`decision-${item.id}`}>
      <span className={styles.decisionText}>
        <span>
          <StatusPill
            tone={serious ? "danger" : "warning"}
            label={serious ? S.decisions.serious : S.decisions.attention}
          />
        </span>
        <span className={styles.decisionTitle}>{item.title}</span>
      </span>
      <LinkButton to={item.action.to} appearance={serious ? "primary" : "secondary"}>
        {item.action.label}
      </LinkButton>
    </li>
  );
}

function SpendingSection({
  domainId,
  display,
}: {
  readonly domainId: string;
  readonly display: CSSProperties;
}): ReactElement {
  const styles = useStyles();
  const isAdmin = useIsAdmin();
  const cost = useCostTile({ domainId });
  const all = (cost.data?.series ?? []).filter((s) => s.unit === "currency");
  const rows = all.filter((s) => !isUnpriced(s));
  const unpriced = rows.length < all.length;
  const parts = spendParts(rows);
  const series = chartSeries(rows);
  let body: ReactNode;
  if (cost.isError) {
    body = (
      <ErrorState
        title={S.spending.errorTitle}
        tone={cost.error instanceof ForbiddenError ? "warning" : "danger"}
        message={cost.error instanceof ForbiddenError ? S.spending.forbidden : undefined}
        onRetry={() => {
          void cost.refetch();
        }}
      />
    );
  } else if (cost.isPending) {
    body = <LoadingState label="Loading spending" variant="card" rows={3} />;
  } else if (parts.length === 0 && unpriced) {
    body = <UnpricedNotice />;
  } else if (parts.length === 0) {
    body =
      // Connecting a source is an administrator's job: anyone else is told to ask, not sent to
      // a page they cannot open.
      isAdmin ? (
        <EmptyStateWithNext
          title={S.spending.emptyTitle}
          next={{ label: S.spending.emptyNext, to: CONNECTORS_HREF }}
        />
      ) : (
        <EmptyStateWithNext title={S.spending.emptyTitle} nextText={SOURCE_STRINGS.askAdmin} />
      );
  } else {
    body = (
      <div className={styles.card}>
        <p className={styles.say} data-testid="spend-sentence">
          {spendSentence(parts, S.window.days)}
        </p>
        {series.length > 0 ? (
          <TimeSeriesChart
            series={series}
            variant="area"
            height={200}
            ariaLabel={S.spending.chartLabel}
          />
        ) : null}
        {unpriced ? <UnpricedNotice /> : null}
      </div>
    );
  }
  return (
    <section className={styles.section} aria-labelledby="briefing-spending">
      <h2 id="briefing-spending" className={styles.h2} style={display}>
        {S.spending.title}
      </h2>
      {body}
      <LinkButton to={withDomain(COST_DASHBOARD_PATH, domainId)}>{S.spending.link}</LinkButton>
    </section>
  );
}

function BriefingBody({
  domainId,
  sources,
  display,
}: {
  readonly domainId: string;
  readonly sources: SourcesRead;
  readonly display: CSSProperties;
}): ReactElement {
  const styles = useStyles();
  const isAdmin = useIsAdmin();
  const attention = useAttentionItems(domainId);
  const cost = useCostTile({ domainId });
  const review = useReviewTile({ domainId });
  const approval = useAwaitingTile({ domainId, state: "awaiting_approval" });
  const confirmation = useAwaitingTile({ domainId, state: "awaiting_confirmation" });

  const all = (cost.data?.series ?? []).filter((s) => s.unit === "currency");
  const rows = all.filter((s) => !isUnpriced(s));
  const firstSpend = spendParts(rows)[0];
  const onlyUnpriced = firstSpend === undefined && all.length > rows.length;
  const entries = sources.entries;
  const sourcesKnown = sources.status === "success";
  const reporting = reportingCount(entries);
  const failing = entries.filter((e) => e.state === "failing").length;
  const notConnected = entries.filter((e) => e.state === "not_connected").length;

  const headlineReady = !attention.loading && sourcesKnown;

  return (
    <div className={styles.root} data-testid="briefing-home">
      <header className={styles.head}>
        <p className={styles.kicker}>{`${S.pageLabel} for ${todayText()}`}</p>
        <Headline style={display}>
          {headlineReady
            ? briefingSentence({
                decisions: attention.items.length,
                unavailable: attention.unavailable,
                reads: attention.reads,
                sourcesReporting: reporting,
                sourcesTotal: entries.length,
              })
            : S.loadingHeadline}
        </Headline>
      </header>

      <div className={styles.figures} data-testid="briefing-figures">
        <div className={styles.figure}>
          {cost.isError ? (
            <KpiCard
              label={S.figures.spendLabel}
              state="error"
              onRetry={() => {
                void cost.refetch();
              }}
            />
          ) : cost.isPending ? (
            <KpiCard label={S.figures.spendLabel} state="loading" />
          ) : onlyUnpriced ? (
            <UnpricedNotice />
          ) : firstSpend === undefined ? (
            <KpiCard
              label={S.figures.spendLabel}
              state="no-data"
              {...(isAdmin ? { next: { label: S.figures.connectNext, to: CONNECTORS_HREF } } : {})}
            />
          ) : (
            <KpiCard
              label={syntheticLabel(S.figures.spendLabel, firstSpend.note !== undefined)}
              value={firstSpend.amount}
            />
          )}
          {firstSpend?.basis != null ? (
            <p className={styles.caption}>{`Shown on an ${firstSpend.basis} basis`}</p>
          ) : null}
        </div>

        <div className={styles.figure}>
          {review.isError ? (
            <KpiCard
              label={S.figures.reviewPlural}
              state="error"
              onRetry={() => {
                void review.refetch();
              }}
            />
          ) : review.data === undefined ? (
            <KpiCard label={S.figures.reviewPlural} state="loading" />
          ) : (
            <KpiCard
              label={pluralFor(
                countText(review.data),
                S.figures.reviewSingular,
                S.figures.reviewPlural,
              )}
              value={countText(review.data)}
            />
          )}
        </div>

        <div className={styles.figure}>
          {approval.isError ? (
            <KpiCard
              label={S.figures.approvalPlural}
              state="error"
              onRetry={() => {
                void approval.refetch();
              }}
            />
          ) : approval.data === undefined ? (
            <KpiCard label={S.figures.approvalPlural} state="loading" />
          ) : (
            <KpiCard
              label={pluralFor(
                countText(approval.data),
                S.figures.approvalSingular,
                S.figures.approvalPlural,
              )}
              value={countText(approval.data)}
            />
          )}
          {confirmation.data === undefined ? null : (
            <p className={styles.caption}>{confirmationCaption(countText(confirmation.data))}</p>
          )}
        </div>

        <div className={styles.figure}>
          {sources.status === "error" ? (
            <KpiCard label={S.figures.sourcesLabel} state="error" />
          ) : !sourcesKnown ? (
            <KpiCard label={S.figures.sourcesLabel} state="loading" />
          ) : entries.length === 0 ? (
            <KpiCard
              label={S.figures.sourcesLabel}
              state="no-data"
              {...(isAdmin ? { next: { label: S.figures.sourcesNext, to: CONNECTORS_HREF } } : {})}
            />
          ) : (
            <KpiCard
              label={S.figures.sourcesLabel}
              value={`${String(reporting)} of ${String(entries.length)}`}
            />
          )}
          {sourcesKnown && entries.length > 0 ? (
            <p className={styles.caption}>{sourcesCaption(failing, notConnected)}</p>
          ) : null}
        </div>
      </div>

      <div className={styles.columns}>
        <section className={styles.section} aria-labelledby="briefing-decisions">
          <h2 id="briefing-decisions" className={styles.h2} style={display}>
            {S.decisions.title}
          </h2>
          {attention.loading && attention.items.length === 0 ? (
            <LoadingState label="Loading decisions" variant="card" rows={3} />
          ) : attention.items.length === 0 ? (
            <EmptyStateWithNext
              title={S.decisions.emptyTitle}
              next={{ label: S.decisions.emptyNext, to: withDomain(MAP_PATH, domainId) }}
            />
          ) : (
            <ul className={styles.list}>
              {attention.items.map((item) => (
                <DecisionItem key={item.id} item={item} />
              ))}
            </ul>
          )}
          {attention.unavailable > 0 ? (
            <p className={styles.note} data-testid="decisions-unavailable">
              {unavailableSentence(attention.unavailable, attention.reads)}
            </p>
          ) : null}
          <LinkButton to={withDomain(REVIEW_PATH, domainId)}>{S.decisions.seeAll}</LinkButton>
        </section>

        <SpendingSection domainId={domainId} display={display} />
      </div>
    </div>
  );
}

/**
 * The Briefing home (PRP-142): one written sentence from counts, the four figures in words,
 * "Needs a decision" with one linked button per item, then spending in a sentence with a chart.
 * It composes the reads `useAttentionItems` and the overview tiles already make (same query keys),
 * so it adds no request of its own; zero or one connected source shows the first-run state.
 */
export function BriefingHome(): ReactElement {
  const styles = useStyles();
  const layout = useUiLayout();
  const display: CSSProperties = {
    fontFamily: layout.typography.displayFamily,
    fontWeight: layout.typography.displayWeight,
  };
  const { domainId, status } = useSelectedDomain();
  const sources = useBriefingSources();

  if (sources.status === "pending") {
    return (
      <div className={styles.root}>
        <Headline style={display}>{S.loadingHeadline}</Headline>
        <LoadingState label="Loading your briefing" rows={4} />
      </div>
    );
  }
  if (sources.status === "success" && connectedCount(sources.entries) <= 1) {
    return (
      <BriefingFirstRun
        entries={sources.entries}
        connected={connectedCount(sources.entries)}
        total={sources.entries.length === 0 ? SOURCE_KEYS.length : sources.entries.length}
      />
    );
  }
  if (domainId === "") {
    return (
      <div className={styles.root}>
        <Headline style={display}>{S.loadingHeadline}</Headline>
        {status === "loading" ? (
          <LoadingState label={S.loadingDomains} rows={2} />
        ) : (
          <EmptyStateWithNext
            title={status === "ready" || status === "forbidden" ? NO_DOMAINS_MESSAGE : S.noDomains}
            nextText={S.noDomainsNext}
          />
        )}
      </div>
    );
  }
  return <BriefingBody domainId={domainId} sources={sources} display={display} />;
}
