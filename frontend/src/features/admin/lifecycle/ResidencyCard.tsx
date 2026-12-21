import type { ReactElement } from "react";
import { DataTable, LoadingState, StatusPill, type StatusTone } from "../../../design-system";
import { QueryErrorState } from "../shared/AdminStates";
import { useResidency } from "./hooks";
import { LIFECYCLE_STRINGS } from "./strings";
import type { WithinPolicy } from "./types";

const S = LIFECYCLE_STRINGS.residency;
const TONE: Readonly<Record<WithinPolicy, StatusTone>> = {
  true: "success",
  false: "danger",
  unknown: "neutral",
};

/**
 * Read-only residency card: the approved-region policy and where each domain (and the interaction
 * content store) sits against it. Its own forbidden state: the report needs customer-level
 * `config.manage`, which a lifecycle manager may not hold.
 */
export function ResidencyCard(): ReactElement {
  const query = useResidency();
  if (query.isError) {
    return (
      <QueryErrorState
        error={query.error}
        onRetry={() => void query.refetch()}
        testIdPrefix="residency-"
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="residency-loading">
        <LoadingState label={S.loading} rows={2} />
      </div>
    );
  }
  const report = query.data.data;
  return (
    <section aria-label={S.title} data-testid="residency-card">
      <h2>{S.title}</h2>
      <p>{S.description}</p>
      <p data-testid="residency-policy">
        {report.policy === "enforced"
          ? S.policy.enforced(report.approved_regions.length)
          : S.policy.unset}
      </p>
      {report.domains.length === 0 ? (
        <p data-testid="residency-empty">{S.empty}</p>
      ) : (
        <DataTable
          label={S.title}
          rows={report.domains}
          getRowId={(row) => row.domain_id}
          getRowProps={() => ({ "data-testid": "residency-row" })}
          columns={[
            {
              key: "domain",
              header: S.headers.domain,
              render: (row) => <code data-slot="entity-id">{row.domain_id}</code>,
            },
            { key: "region", header: S.headers.region, render: (row) => row.residency_region },
            {
              key: "within",
              header: S.headers.within,
              render: (row) => (
                <StatusPill label={S.within[row.within_policy]} tone={TONE[row.within_policy]} />
              ),
            },
          ]}
        />
      )}
      {report.content_store === null ? null : (
        <p data-testid="residency-content-store">
          {S.contentStore(report.content_store.storage_account)}{" "}
          <StatusPill
            label={S.within[report.content_store.within_policy]}
            tone={TONE[report.content_store.within_policy]}
          />
          {report.content_store.region === null ? <> {S.contentStoreRegion}</> : null}
        </p>
      )}
    </section>
  );
}
