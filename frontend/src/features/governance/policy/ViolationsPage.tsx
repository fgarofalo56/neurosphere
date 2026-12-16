import { Button, Field, Input, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../../app/domain";
import { ForbiddenError, type ApiError } from "../../../api";
import {
  DataTable,
  EmptyStateWithNext,
  EntityName,
  ErrorState,
  LoadingState,
  PageTemplate,
  StatusPill,
  Timestamp,
  type DataTableColumn,
  type StatusTone,
} from "../../../design-system";
import { NoAccessState, NotEnabledState } from "../shared/states";
import { flattenCursorPages, useViolations } from "./data";
import { policiesHref, violationHref } from "./paths";
import {
  KNOWN_RULE_KINDS,
  type PolicySeverity,
  type ViolationFilters,
  type ViolationStatus,
  type ViolationView,
} from "./types";
import {
  RULE_KIND_LABELS,
  SEVERITY_LABELS,
  SHARED_STRINGS,
  VIOLATION_STATUS_LABELS,
  labelOf,
  violationPhrase,
} from "./strings";
import { VIOLATION_STRINGS } from "./violationStrings";

const S = VIOLATION_STRINGS.list;

const useStyles = makeStyles({
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  filters: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
    gap: tokens.spacingHorizontalM,
    alignItems: "end",
  },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  cell: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalXXS },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
});

export const SEVERITIES: readonly PolicySeverity[] = ["low", "medium", "high", "critical"];
export const VIOLATION_STATUSES: readonly ViolationStatus[] = [
  "open",
  "excepted",
  "resolved",
  "superseded",
];

export function severityTone(severity: string): StatusTone {
  if (severity === "critical" || severity === "high") return "danger";
  return severity === "medium" ? "warning" : "neutral";
}

export function violationTone(status: string): StatusTone {
  if (status === "open") return "danger";
  if (status === "excepted") return "warning";
  return status === "resolved" ? "success" : "neutral";
}

/** Shared load failure rendering for the violation and exception pages (403, 503, other). */
export function PolicyLoadError({ error }: { readonly error: ApiError }): ReactElement {
  if (error instanceof ForbiddenError || error.status === 403) {
    return <NoAccessState what="governance policy" correlationId={error.correlationId} />;
  }
  if (
    error.problem?.reason === "capability_unavailable" ||
    error.problem?.code === "capability_unavailable" ||
    error.code === "capability_unavailable"
  ) {
    return (
      <div data-testid="engine-off">
        <NotEnabledState what="The governance policy engine" />
      </div>
    );
  }
  const reference = error.correlationId !== "" ? ` (reference ${error.correlationId})` : "";
  if (error.status === 503 || error.status === 0) {
    return (
      <ErrorState
        testId="unavailable-state"
        title={VIOLATION_STRINGS.errors.unavailableTitle}
        message={`${VIOLATION_STRINGS.errors.unavailable}${reference}`}
      />
    );
  }
  return (
    <ErrorState
      testId="error-state"
      title={VIOLATION_STRINGS.errors.loadFailed}
      message={`${SHARED_STRINGS.failed}${reference}`}
    />
  );
}

interface Applied {
  readonly status: ViolationStatus | "";
  readonly severity: PolicySeverity | "";
  readonly policyId: string;
  readonly ruleKind: string;
}

const EMPTY: Applied = { status: "", severity: "", policyId: "", ruleKind: "" };

function FilterForm({
  applied,
  kinds,
  onApply,
}: {
  readonly applied: Applied;
  readonly kinds: readonly string[];
  readonly onApply: (next: Applied) => void;
}): ReactElement {
  const styles = useStyles();
  const [draft, setDraft] = useState<Applied>(applied);
  return (
    <form
      aria-label={S.filters}
      className={styles.section}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        onApply({ ...draft, policyId: draft.policyId.trim() });
      }}
    >
      <div className={styles.filters}>
        <Field label={S.status}>
          <Select
            value={draft.status}
            data-testid="filter-status"
            onChange={(_e, d) => setDraft({ ...draft, status: d.value as Applied["status"] })}
          >
            <option value="">{S.any}</option>
            {VIOLATION_STATUSES.map((v) => (
              <option key={v} value={v}>
                {labelOf(VIOLATION_STATUS_LABELS, v)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={S.severity}>
          <Select
            value={draft.severity}
            data-testid="filter-severity"
            onChange={(_e, d) => setDraft({ ...draft, severity: d.value as Applied["severity"] })}
          >
            <option value="">{S.any}</option>
            {SEVERITIES.map((v) => (
              <option key={v} value={v}>
                {labelOf(SEVERITY_LABELS, v)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={S.policy}>
          <Input
            value={draft.policyId}
            maxLength={128}
            data-testid="filter-policy"
            onChange={(_e, d) => setDraft({ ...draft, policyId: d.value })}
          />
        </Field>
        <Field label={S.ruleKind} hint={S.ruleKindHint}>
          <Select
            value={draft.ruleKind}
            data-testid="filter-rule-kind"
            onChange={(_e, d) => setDraft({ ...draft, ruleKind: d.value })}
          >
            <option value="">{S.any}</option>
            {kinds.map((k) => (
              <option key={k} value={k}>
                {labelOf(RULE_KIND_LABELS, k)}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className={styles.actions}>
        <Button type="submit" appearance="primary">
          {S.apply}
        </Button>
        <Button
          onClick={() => {
            setDraft(EMPTY);
            onApply(EMPTY);
          }}
        >
          {S.clear}
        </Button>
      </div>
    </form>
  );
}

function ViolationList({
  domainId,
  applied,
}: {
  readonly domainId: string;
  readonly applied: Applied;
}): ReactElement {
  const styles = useStyles();
  const server: ViolationFilters = {
    status: applied.status === "" ? undefined : applied.status,
    severity: applied.severity === "" ? undefined : applied.severity,
    policyId: applied.policyId === "" ? undefined : applied.policyId,
  };
  const query = useViolations(domainId, server);
  if (query.isError) return <PolicyLoadError error={query.error} />;
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="violation-list-loading">
        <LoadingState label={SHARED_STRINGS.loading} rows={5} />
      </div>
    );
  }
  const loaded = flattenCursorPages<ViolationView>(query.data);
  const items =
    applied.ruleKind === ""
      ? loaded
      : loaded.filter((v) => (v.violation.rule_kind as string) === applied.ruleKind);
  const columns: readonly DataTableColumn<ViolationView>[] = [
    {
      key: "subject",
      header: S.columns.subject,
      minWidth: "220px",
      render: (v) => (
        <div className={styles.cell}>
          <EntityName
            id={v.violation.subject.canonical_id}
            kind={v.violation.subject.entity_type}
          />
          <Link
            to={violationHref(domainId, v.violation.violation_id)}
            className={styles.link}
            aria-label={`${S.open} ${v.violation.subject.canonical_id}`}
          >
            {S.open}
          </Link>
        </div>
      ),
    },
    {
      key: "rule",
      header: S.columns.rule,
      render: (v) => `${v.violation.rule_id} (${labelOf(RULE_KIND_LABELS, v.violation.rule_kind)})`,
    },
    { key: "policy", header: S.columns.policy, render: (v) => v.violation.policy_id },
    {
      key: "severity",
      header: S.columns.severity,
      render: (v) => (
        <StatusPill
          label={labelOf(SEVERITY_LABELS, v.violation.severity)}
          tone={severityTone(v.violation.severity)}
        />
      ),
    },
    {
      key: "status",
      header: S.columns.status,
      render: (v) => (
        <StatusPill
          label={violationPhrase(v.violation.status)}
          tone={violationTone(v.violation.status)}
        />
      ),
    },
    {
      key: "lastSeen",
      header: S.columns.lastSeen,
      render: (v) => <Timestamp value={v.violation.last_seen_at} />,
    },
  ];
  return (
    <section className={styles.section} aria-labelledby="violation-list-heading">
      <h2 id="violation-list-heading" className={styles.heading}>
        {S.heading}
      </h2>
      {items.length === 0 ? (
        <div data-testid="empty-state">
          {loaded.length === 0 ? (
            <EmptyStateWithNext
              title={S.empty}
              next={{ label: S.emptyNext, to: policiesHref(domainId) }}
            />
          ) : (
            <EmptyStateWithNext title={S.noMatchLoaded} nextText={S.noMatchNext} />
          )}
        </div>
      ) : (
        <DataTable
          label={S.heading}
          columns={columns}
          rows={items}
          getRowId={(v) => v.violation.violation_id}
          getRowProps={() => ({ "data-testid": "violation-row" })}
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

export function ViolationsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const [applied, setApplied] = useState<Applied>(EMPTY);
  return (
    <PageTemplate title={S.title} summary={S.description} help={S.help}>
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext title={S.domainRequired} nextText={S.domainNext} />
        </div>
      ) : (
        <>
          <FilterForm
            key={domainId}
            applied={applied}
            kinds={KNOWN_RULE_KINDS}
            onApply={setApplied}
          />
          <ViolationList domainId={domainId} applied={applied} />
        </>
      )}
    </PageTemplate>
  );
}
