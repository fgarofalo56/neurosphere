import { Field, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  type DataTableColumn,
} from "../../design-system";
import { NotEnabledState } from "../governance/shared/states";
import { useIncidents } from "./data";
import { IncidentProblem, Person, SeverityText, StatusText } from "./parts";
import { ALERT_RULES_ROUTE, incidentHref } from "./paths";
import { SEVERITY_LABELS, SOURCE_LABELS, STATUS_LABELS, STRINGS, labelOf } from "./strings";
import type { IncidentView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  filters: {
    display: "flex",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
    alignItems: "end",
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

function FilterSelect({
  label,
  value,
  options,
  onChange,
  testId,
}: {
  readonly label: string;
  readonly value: string;
  readonly options: Readonly<Record<string, string>>;
  readonly onChange: (value: string) => void;
  readonly testId: string;
}): ReactElement {
  return (
    <Field label={label}>
      <Select data-testid={testId} value={value} onChange={(_e, d) => onChange(d.value)}>
        <option value="">{STRINGS.filters.any}</option>
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </Select>
    </Field>
  );
}

function IncidentList({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const [status, setStatus] = useState("");
  const [severity, setSeverity] = useState("");
  const [source, setSource] = useState("");
  const query = useIncidents({ domainId, status, severity, source });
  const columns: readonly DataTableColumn<IncidentView>[] = [
    {
      key: "incident",
      header: STRINGS.columns.incident,
      minWidth: "240px",
      render: (i) => (
        <Link to={incidentHref(i.incident_id, i.domain_id)} className={styles.link}>
          {i.title}
        </Link>
      ),
    },
    {
      key: "status",
      header: STRINGS.columns.status,
      render: (i) => <StatusText status={i.status} />,
    },
    {
      key: "severity",
      header: STRINGS.columns.severity,
      render: (i) => <SeverityText severity={i.severity} />,
    },
    {
      key: "source",
      header: STRINGS.columns.source,
      render: (i) => (i.source === null ? "" : labelOf(SOURCE_LABELS, i.source)),
    },
    { key: "opened", header: STRINGS.columns.opened, render: (i) => i.opened_at },
    { key: "signals", header: STRINGS.columns.signals, render: (i) => String(i.signal_count) },
    { key: "owner", header: STRINGS.columns.owner, render: (i) => <Person id={i.owner_id} /> },
  ];
  let body: ReactElement;
  if (query.isError) {
    body = (
      <IncidentProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  } else if (query.isPending) {
    body = (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={3} />
      </div>
    );
  } else if (!query.data.available) {
    body = (
      <NotEnabledState
        what={STRINGS.notEnabled}
        testId="incidents-off"
        detail={`(${query.data.unavailable_reason ?? "incidents_unconfigured"})`}
      />
    );
  } else if (query.data.items.length === 0) {
    body = (
      <EmptyStateWithNext
        testId="empty-state"
        title={STRINGS.emptyTitle}
        description={STRINGS.emptyBody}
        nextText={STRINGS.emptyNext}
      />
    );
  } else {
    body = (
      <DataTable
        label={STRINGS.tableLabel}
        columns={columns}
        rows={query.data.items}
        getRowId={(i) => i.incident_id}
        getRowProps={() => ({ "data-testid": "incident-row" })}
      />
    );
  }
  return (
    <div className={styles.stack}>
      <div className={styles.filters} data-testid="incident-filters">
        <FilterSelect
          label={STRINGS.filters.status}
          value={status}
          options={STATUS_LABELS}
          onChange={setStatus}
          testId="filter-status"
        />
        <FilterSelect
          label={STRINGS.filters.severity}
          value={severity}
          options={SEVERITY_LABELS}
          onChange={setSeverity}
          testId="filter-severity"
        />
        <FilterSelect
          label={STRINGS.filters.source}
          value={source}
          options={SOURCE_LABELS}
          onChange={setSource}
          testId="filter-source"
        />
      </div>
      {domainId !== "" ? <p className={styles.muted}>{STRINGS.filters.domainNote}</p> : null}
      {body}
      {query.data?.truncated === true ? <p className={styles.muted}>{STRINGS.truncated}</p> : null}
      <p className={styles.muted}>
        <Link to={`/${ALERT_RULES_ROUTE}`} className={styles.link}>
          {STRINGS.rulesLink}
        </Link>
      </p>
    </div>
  );
}

/** Incidents of the domains the caller can read, newest first, with filters. */
export function IncidentsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate
      title={STRINGS.pageTitle}
      summary={STRINGS.pageSummary}
      data-testid="incidents-page"
    >
      <IncidentList key={domainId} domainId={domainId} />
    </PageTemplate>
  );
}
