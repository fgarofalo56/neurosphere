import type { ReactElement } from "react";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  StatusPill,
  formatDuration,
  type StatusTone,
} from "../../../design-system";
import { QueryErrorState } from "../shared/AdminStates";
import { useCoverage } from "./hooks";
import { COVERAGE_STRINGS as S, coverageReasonText, verificationUrl } from "./strings";
import type { CoverageEntry, CoverageState } from "./types";
import { ADMIN_NEXT } from "../shared/nextSteps";

export const COVERAGE_UNCONFIGURED = "admin_coverage_unconfigured";

const TONE: Readonly<Record<CoverageState, StatusTone>> = {
  healthy: "success",
  degraded: "warning",
  rate_limited: "warning",
  failing: "danger",
  not_built: "neutral",
  idle: "info",
  not_configured: "neutral",
  awaiting_first_run: "info",
  disabled: "neutral",
  stale: "danger",
};

function Time({ at }: { readonly at: string | null }): ReactElement {
  return at === null ? <span>{S.neverRun}</span> : <time dateTime={at}>{at}</time>;
}

function StateCell({ row }: { readonly row: CoverageEntry }): ReactElement {
  const text = S.states[row.state];
  return (
    <span title={text.explain}>
      <StatusPill label={text.label} tone={TONE[row.state]} />
      <br />
      <span data-testid="coverage-state-explain">
        {row.state === "not_built" && row.not_built_reason !== null
          ? row.not_built_reason
          : text.explain}
      </span>
    </span>
  );
}

function ReasonCell({ row }: { readonly row: CoverageEntry }): ReactElement {
  if (row.reason === null) return <span>{S.none}</span>;
  return (
    <span title={row.reason}>
      <span>{coverageReasonText(row.reason)}</span>
      <br />
      <code>{row.reason}</code>
    </span>
  );
}

function VerificationCell({ row }: { readonly row: CoverageEntry }): ReactElement {
  const url = verificationUrl(row.verification_file);
  if (url === null) return <span data-testid="coverage-no-verification">{S.noVerification}</span>;
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer noopener"
      aria-label={`${S.verificationLink}: ${row.display_name}`}
    >
      {S.verificationLink}
    </a>
  );
}

function Loading(): ReactElement {
  return (
    <div aria-busy="true" data-testid="loading-state">
      <LoadingState label={S.loading} rows={3} />
    </div>
  );
}

function Body(): ReactElement {
  const query = useCoverage();
  if (query.isError) {
    if (query.error.problem?.reason === COVERAGE_UNCONFIGURED) {
      return (
        <div data-testid="coverage-not-configured">
          <EmptyStateWithNext
            title={S.notConfigured}
            next={ADMIN_NEXT.system}
            description={S.notConfiguredHint}
          />
        </div>
      );
    }
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading />;
  const page = query.data.data;
  const H = S.headers;
  return (
    <>
      {page.truncated ? <p data-testid="coverage-truncated">{S.truncated}</p> : null}
      {page.items.length === 0 ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext
            title={S.empty}
            next={ADMIN_NEXT.connectors}
            description={S.emptyHint}
          />
        </div>
      ) : (
        <DataTable
          label={S.tableLabel}
          rows={[...page.items]}
          getRowId={(row) => `${row.connector_kind}|${row.config_id ?? ""}`}
          getRowProps={() => ({ "data-testid": "coverage-row" })}
          columns={[
            {
              key: "connector",
              header: H.connector,
              render: (row) => (
                <>
                  {row.display_name}
                  <br />
                  <code>{row.connector_kind}</code>
                </>
              ),
            },
            {
              key: "configuration",
              header: H.configuration,
              render: (row) => (row.config_id === null ? S.none : <code>{row.config_id}</code>),
            },
            { key: "state", header: H.state, render: (row) => <StateCell row={row} /> },
            { key: "reason", header: H.reason, render: (row) => <ReasonCell row={row} /> },
            {
              key: "coverage",
              header: H.coverage,
              render: (row) => (
                <span data-testid="coverage-answered">
                  {S.coverage(row.coverage_answered, row.coverage_expected)}
                </span>
              ),
            },
            {
              key: "lag",
              header: H.lag,
              render: (row) => (
                <span data-testid="coverage-lag">
                  {row.freshness_lag_ms === null ? S.unknown : formatDuration(row.freshness_lag_ms)}
                </span>
              ),
            },
            { key: "lastRun", header: H.lastRun, render: (row) => <Time at={row.last_run_at} /> },
            {
              key: "lastSuccess",
              header: H.lastSuccess,
              render: (row) => <Time at={row.last_success_at} />,
            },
            {
              key: "verification",
              header: H.verification,
              render: (row) => <VerificationCell row={row} />,
            },
          ]}
        />
      )}
    </>
  );
}

/**
 * Connector coverage (PRP-117 item 6). Read-only: one row per installed connector or stored
 * configuration, with its state, reason, coverage, freshness and verification page. Unknown
 * values are shown as "Unknown", never as 0.
 */
export function CoveragePage(): ReactElement {
  return (
    <PageTemplate title={S.title} summary={S.description} help={S.descriptionHelp} layout="stack">
      <Body />
    </PageTemplate>
  );
}
