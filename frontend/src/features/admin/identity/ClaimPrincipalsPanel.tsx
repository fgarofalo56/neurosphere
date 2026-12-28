import type { ReactElement } from "react";
import { Link } from "react-router";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  Panel,
  Timestamp,
} from "../../../design-system";
import { principalHref } from "../shared/adminPaths";
import { CopyableId, QueryErrorState } from "../shared/AdminStates";
import { useClaimPrincipals } from "./hooks";
import { MY_ACCESS_ID } from "./MyAccessPanel";
import { IDENTITY_STRINGS } from "./strings";

const S = IDENTITY_STRINGS.claimPrincipals;

function Body(): ReactElement {
  const query = useClaimPrincipals(null);
  if (query.isError) {
    return (
      <QueryErrorState
        error={query.error}
        onRetry={() => void query.refetch()}
        accessAnchor={MY_ACCESS_ID}
        testIdPrefix="claim-principals-"
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="claim-principals-loading">
        <LoadingState label={S.loading} rows={2} />
      </div>
    );
  }
  const { items, truncated, window_days: days } = query.data;
  if (items.length === 0) {
    return (
      <div data-testid="claim-principals-empty">
        <EmptyStateWithNext title={S.empty(days)} nextText={S.emptyNext} />
      </div>
    );
  }
  return (
    <>
      {truncated ? <p data-testid="claim-principals-truncated">{S.truncated}</p> : null}
      <DataTable
        label={S.title}
        rows={items}
        getRowId={(row) => row.principal_id}
        getRowProps={() => ({ "data-testid": "claim-principal-row" })}
        columns={[
          {
            key: "principal",
            header: S.headers.principal,
            render: (row) => (
              <span>
                <Link to={principalHref(row.principal_id)}>
                  <span data-slot="entity-id">{row.principal_id}</span>
                </Link>{" "}
                <CopyableId value={row.principal_id} label="principal id" />
              </span>
            ),
          },
          { key: "roles", header: S.headers.roles, render: (row) => row.roles.join(", ") },
          {
            key: "source",
            header: S.headers.source,
            render: (row) => row.claims.map((claim) => S.claims[claim]).join(", "),
          },
          { key: "domains", header: S.headers.domains, render: (row) => row.domain_count },
          {
            key: "seen",
            header: S.headers.seen,
            render: (row) => <Timestamp value={row.last_seen_at} />,
          },
        ]}
      />
    </>
  );
}

/** Issue 333: people whose roles come from the Entra role mapping, which the list above omits. */
export function ClaimPrincipalsPanel(): ReactElement {
  return (
    <Panel title={S.title} landmark="region" testId="claim-principals-panel">
      <p>{S.description}</p>
      <Body />
    </Panel>
  );
}
