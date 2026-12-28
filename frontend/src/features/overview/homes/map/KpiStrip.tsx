import { makeStyles, tokens } from "@fluentui/react-components";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { KpiCard, formatCurrency } from "../../../../design-system";
import { isUnpriced, seriesUsesSyntheticPrices } from "../../../dashboards/prices";
import { syntheticLabel } from "../../../dashboards/strings";
import type { Series } from "../../../dashboards/types";
import { UnpricedNotice } from "../../../dashboards/UnpricedNotice";
import { CONNECTORS_HREF } from "../../../source-status/strings";
import {
  countText,
  useAwaitingTile,
  useCostTile,
  useReviewTile,
  type CostResponse,
  type PagedList,
} from "../../data";
import { MAP_HOME_STRINGS as S } from "./strings";

const useStyles = makeStyles({
  strip: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
    gap: tokens.spacingHorizontalS,
  },
});

type CountQuery = Pick<UseQueryResult<PagedList<unknown>>, "data" | "isError" | "refetch">;

/** A list count as a KPI: loading skeleton, "Could not load" with Retry, or the figure. */
function CountKpi({
  label,
  query,
  testId,
}: {
  readonly label: string;
  readonly query: CountQuery;
  readonly testId: string;
}): ReactElement {
  if (query.isError) {
    return <KpiCard label={label} state="error" onRetry={() => void query.refetch()} />;
  }
  if (query.data === undefined) return <KpiCard label={label} state="loading" />;
  return <KpiCard label={label} value={countText(query.data)} testId={testId} />;
}

/** The latest known figure of a cost series, or null while it has none. */
function knownTotal(series: Series): number | null {
  const total = series.total;
  return total.status === "known" && total.value !== null ? total.value : null;
}

/** One card per currency series. Estimated and invoiced series are never added together. */
function CostKpis({ query }: { readonly query: UseQueryResult<CostResponse> }): ReactElement {
  if (query.isError) {
    return <KpiCard label={S.spend(7, null)} state="error" onRetry={() => void query.refetch()} />;
  }
  if (query.data === undefined) return <KpiCard label={S.spend(7, null)} state="loading" />;
  const rows = query.data.series.filter((s) => s.unit === "currency");
  if (rows.length === 0) {
    return (
      <KpiCard
        label={S.spend(7, null)}
        state="no-data"
        next={{ label: S.connectBilling, to: CONNECTORS_HREF }}
      />
    );
  }
  const priced = rows.filter((s) => !isUnpriced(s));
  return (
    <>
      {priced.map((series) => {
        const total = knownTotal(series);
        const currency = series.currency;
        const label = syntheticLabel(S.spend(7, series.kind), seriesUsesSyntheticPrices(series));
        return total === null || currency === null ? (
          <KpiCard
            key={series.key}
            label={label}
            state="no-data"
            next={{ label: S.connectBilling, to: CONNECTORS_HREF }}
          />
        ) : (
          <KpiCard
            key={series.key}
            label={label}
            value={formatCurrency(total, currency)}
            testId="kpi-spend"
          />
        );
      })}
      {priced.length < rows.length ? <UnpricedNotice /> : null}
    </>
  );
}

/**
 * The KPI strip of the Map home. It composes the overview tiles' own reads (same query keys, so
 * a request is made once): spend, the review queue and the two action queues, which are shown
 * apart and never added. Each tile has its own loading, error and value state.
 */
export function KpiStrip({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const cost = useCostTile({ domainId });
  const review = useReviewTile({ domainId });
  const approval = useAwaitingTile({ domainId, state: "awaiting_approval" });
  const confirmation = useAwaitingTile({ domainId, state: "awaiting_confirmation" });
  return (
    <div className={styles.strip} role="group" aria-label={S.kpiRegion} data-testid="kpi-strip">
      <CostKpis query={cost} />
      <CountKpi label={S.waitingReview} query={review} testId="kpi-review" />
      <CountKpi label={S.waitingApproval} query={approval} testId="kpi-approval" />
      <CountKpi label={S.waitingConfirmation} query={confirmation} testId="kpi-confirmation" />
    </div>
  );
}
