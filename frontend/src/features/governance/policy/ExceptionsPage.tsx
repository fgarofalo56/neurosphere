import { Button, Field, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  EntityName,
  LoadingState,
  PageTemplate,
  StatusPill,
  Timestamp,
  type DataTableColumn,
} from "../../../design-system";
import { flattenCursorPages, useExceptions } from "./data";
import { reviewItemHref, violationsHref } from "./paths";
import { EXCEPTION_STATUS_LABELS, SHARED_STRINGS, UNKNOWN, labelOf } from "./strings";
import type { ExceptionStatus, ExceptionView } from "./types";
import { VIOLATION_STRINGS } from "./violationStrings";
import { PolicyLoadError } from "./ViolationsPage";

const S = VIOLATION_STRINGS.exceptions;

const STATUSES: readonly ExceptionStatus[] = [
  "requested",
  "approved",
  "rejected",
  "expired",
  "revoked",
];

const useStyles = makeStyles({
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  filters: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
    gap: tokens.spacingHorizontalM,
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
});

function ExceptionList({
  domainId,
  status,
}: {
  readonly domainId: string;
  readonly status: ExceptionStatus | "";
}): ReactElement {
  const styles = useStyles();
  const query = useExceptions(domainId, { status: status === "" ? undefined : status });
  if (query.isError) return <PolicyLoadError error={query.error} />;
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="exception-list-loading">
        <LoadingState label={SHARED_STRINGS.loading} rows={5} />
      </div>
    );
  }
  const items = flattenCursorPages<ExceptionView>(query.data);
  const columns: readonly DataTableColumn<ExceptionView>[] = [
    {
      key: "status",
      header: S.columns.status,
      render: (e) => (
        <StatusPill
          label={labelOf(EXCEPTION_STATUS_LABELS, e.exception.status)}
          tone={e.exception.status === "approved" ? "success" : "neutral"}
        />
      ),
    },
    {
      key: "subject",
      header: S.columns.subject,
      minWidth: "220px",
      render: (e) =>
        e.exception.subject?.canonical_id === undefined ? (
          UNKNOWN
        ) : (
          <EntityName
            id={e.exception.subject.canonical_id}
            kind={e.exception.subject.entity_type}
          />
        ),
    },
    {
      key: "rule",
      header: S.columns.rule,
      render: (e) => e.exception.rule_id,
    },
    {
      key: "requester",
      header: S.columns.requester,
      render: (e) =>
        e.exception.requested_by == null ? (
          UNKNOWN
        ) : (
          <EntityName id={e.exception.requested_by} kind="person" />
        ),
    },
    {
      key: "expires",
      header: S.columns.expires,
      render: (e) => <Timestamp value={e.exception.expires_at} />,
    },
    {
      key: "review",
      header: S.columns.review,
      render: (e) =>
        e.exception.review_item_id === null || e.exception.review_item_id === undefined ? (
          S.noReview
        ) : (
          <Link to={reviewItemHref(e.exception.review_item_id)} className={styles.link}>
            {S.openReview} <span data-slot="entity-id">{e.exception.review_item_id}</span>
          </Link>
        ),
    },
  ];
  return (
    <section className={styles.section} aria-labelledby="exception-list-heading">
      <h2 id="exception-list-heading" className={styles.heading}>
        {S.heading}
      </h2>
      {items.length === 0 ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext
            title={S.empty}
            next={{ label: S.emptyNext, to: violationsHref(domainId) }}
          />
        </div>
      ) : (
        <DataTable
          label={S.heading}
          columns={columns}
          rows={items}
          getRowId={(e) => e.exception.exception_id}
          getRowProps={() => ({ "data-testid": "exception-row" })}
        />
      )}
      {query.hasNextPage ? (
        <div>
          <Button
            onClick={() => void query.fetchNextPage()}
            disabled={query.isFetchingNextPage}
            data-testid="load-more"
          >
            {S.loadMore}
          </Button>
        </div>
      ) : null}
    </section>
  );
}

export function ExceptionsPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  const [status, setStatus] = useState<ExceptionStatus | "">("");
  return (
    <PageTemplate title={S.title} summary={S.description}>
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext title={S.domainRequired} nextText={S.domainNext} />
        </div>
      ) : (
        <>
          <div className={styles.filters}>
            <Field label={S.status}>
              <Select
                value={status}
                data-testid="filter-status"
                onChange={(_e, d) => setStatus(d.value as ExceptionStatus | "")}
              >
                <option value="">{S.any}</option>
                {STATUSES.map((v) => (
                  <option key={v} value={v}>
                    {labelOf(EXCEPTION_STATUS_LABELS, v)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <ExceptionList domainId={domainId} status={status} />
        </>
      )}
    </PageTemplate>
  );
}
