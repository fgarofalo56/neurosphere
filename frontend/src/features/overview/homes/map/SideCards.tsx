import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import {
  ErrorState,
  HealthIndicator,
  LoadingState,
  Sparkline,
  formatCurrency,
  type HealthState,
} from "../../../../design-system";
import { COST_DASHBOARD_PATH } from "../../../dashboards/paths";
import { isUnpriced, seriesUsesSyntheticPrices } from "../../../dashboards/prices";
import { STRINGS as DASHBOARD_STRINGS } from "../../../dashboards/strings";
import { UnpricedNotice } from "../../../dashboards/UnpricedNotice";
import { AdminActionLink } from "../../../source-status";
import { SOURCE_LABELS, CONNECTORS_HREF } from "../../../source-status/strings";
import type { SourceState, SourceStatusEntry } from "../../../source-status/types";
import { useCostTile } from "../../data";
import { MAP_HOME_STRINGS as S, SOURCE_STATE_WORDS } from "./strings";

const useStyles = makeStyles({
  card: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
    minWidth: 0,
    boxSizing: "border-box",
    padding: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusLarge,
  },
  head: { display: "flex", alignItems: "baseline", justifyContent: "space-between" },
  title: {
    margin: 0,
    fontSize: tokens.fontSizeBase300,
    fontWeight: tokens.fontWeightSemibold,
    color: tokens.colorNeutralForeground2,
  },
  list: { listStyle: "none", margin: 0, padding: 0, display: "grid", rowGap: "4px" },
  row: { display: "flex", alignItems: "center", columnGap: tokens.spacingHorizontalS },
  state: { marginInlineStart: "auto", fontSize: tokens.fontSizeBase200 },
  big: { fontSize: tokens.fontSizeBase600, fontWeight: tokens.fontWeightBold },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
});

const SOURCE_HEALTH: Readonly<Record<SourceState, HealthState>> = {
  connected: "ok",
  connected_no_data: "degraded",
  failing: "failing",
  not_connected: "unknown",
};

/** The four sources, each with a health mark and words (never colour alone). */
export function SourcesCard({
  sources,
}: {
  readonly sources: readonly SourceStatusEntry[];
}): ReactElement {
  const styles = useStyles();
  return (
    <section className={styles.card} aria-label={S.sourcesHeading} data-testid="sources-card">
      <div className={styles.head}>
        <h2 className={styles.title}>{S.sourcesHeading}</h2>
        <AdminActionLink href={CONNECTORS_HREF} label={S.sourcesManage} />
      </div>
      <ul className={styles.list}>
        {sources.map((entry) => (
          <li key={entry.source} className={styles.row}>
            <HealthIndicator
              state={SOURCE_HEALTH[entry.state]}
              label={SOURCE_LABELS[entry.source]}
            />
            <span className={styles.state}>
              {entry.available ? SOURCE_STATE_WORDS[entry.state] : "Not available in this release"}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * Daily spend: the latest day of the first currency series and a sparkline of the window. Reads
 * the overview cost tile (same key, no extra request). Unknown points break the line, never 0.
 */
export function SpendCard({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const q = useCostTile({ domainId });
  const rows = q.data?.series.filter((s) => s.unit === "currency") ?? [];
  const series = rows.find((s) => !isUnpriced(s));
  const unpriced = rows.some(isUnpriced);
  const values = (series?.points ?? []).map((p) =>
    p.value.status === "known" && p.value.value !== null ? p.value.value : null,
  );
  const latest = [...values].reverse().find((v): v is number => v !== null);
  const currency = series?.currency ?? null;
  return (
    <section className={styles.card} aria-label={S.spendHeading} data-testid="spend-card">
      <div className={styles.head}>
        <h2 className={styles.title}>{S.spendHeading}</h2>
        <Link to={`${COST_DASHBOARD_PATH}?domain_id=${encodeURIComponent(domainId)}`}>
          {S.spendInvestigate}
        </Link>
      </div>
      {q.isPending ? <LoadingState label="Loading spend" variant="inline" /> : null}
      {q.isError ? (
        <ErrorState title={S.spendFailed} variant="inline" onRetry={() => void q.refetch()} />
      ) : null}
      {unpriced ? <UnpricedNotice /> : null}
      {q.data !== undefined &&
      !(unpriced && series === undefined) &&
      (series === undefined || latest === undefined || currency === null) ? (
        <span className={styles.muted}>{S.spendNoData}</span>
      ) : null}
      {series !== undefined && latest !== undefined && currency !== null ? (
        <>
          <div>
            <span className={styles.big}>{formatCurrency(latest, currency)}</span>{" "}
            <span className={styles.muted}>{S.spendYesterday}</span>
          </div>
          {seriesUsesSyntheticPrices(series) ? (
            <span className={styles.muted}>{DASHBOARD_STRINGS.syntheticPrices}</span>
          ) : null}
          <Sparkline
            values={values}
            label="Daily spend"
            kind={series.kind}
            unit="currency"
            currency={currency}
            width={220}
            height={40}
          />
        </>
      ) : null}
    </section>
  );
}
