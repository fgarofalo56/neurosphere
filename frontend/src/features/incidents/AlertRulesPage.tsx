import { Button, Field, Input, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  type DataTableColumn,
} from "../../design-system";
import { NotEnabledState } from "../governance/shared/states";
import { useAlertRules, useCreateRule, useDisableRule } from "./data";
import { IncidentProblem, SeverityText, WriteError } from "./parts";
import { INCIDENTS_ROUTE } from "./paths";
import { SEVERITY_LABELS, SOURCE_LABELS, STRINGS, labelOf } from "./strings";
import type { RuleView } from "./types";

const R = STRINGS.rules;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  form: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalM,
    maxWidth: "900px",
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

function Options({ labels }: { readonly labels: Readonly<Record<string, string>> }) {
  return (
    <>
      {Object.entries(labels).map(([key, text]) => (
        <option key={key} value={key}>
          {text}
        </option>
      ))}
    </>
  );
}

function CreateRuleForm({ defaultDomain }: { readonly defaultDomain: string }): ReactElement {
  const styles = useStyles();
  const create = useCreateRule();
  const [ruleId, setRuleId] = useState("");
  const [name, setName] = useState("");
  const [domain, setDomain] = useState(defaultDomain);
  const [source, setSource] = useState("policy_violation");
  const [minSeverity, setMinSeverity] = useState("medium");
  const [severity, setSeverity] = useState("high");
  const [threshold, setThreshold] = useState("1");
  const [windowMinutes, setWindowMinutes] = useState("60");
  const [cooldown, setCooldown] = useState("15");
  const [done, setDone] = useState(false);
  const ready = ruleId.trim() !== "" && name.trim() !== "" && domain.trim() !== "";
  const submit = async (): Promise<void> => {
    setDone(false);
    try {
      await create.mutateAsync({
        alert_rule_id: ruleId.trim(),
        display_name: name.trim(),
        domain_id: domain.trim(),
        source,
        conditions: {
          min_severity: minSeverity,
          count_threshold: Number(threshold),
          window_minutes: Number(windowMinutes),
        },
        on_match: "notify_and_open_incident",
        enabled: true,
        severity,
        cooldown_minutes: Number(cooldown),
      });
      setDone(true);
      setRuleId("");
      setName("");
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <Panel title={R.createTitle} landmark="region">
      <form
        className={styles.form}
        data-testid="create-rule-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Field label={R.id} hint={R.idHint} required>
          <Input value={ruleId} onChange={(_e, d) => setRuleId(d.value)} />
        </Field>
        <Field label={R.name} required>
          <Input value={name} onChange={(_e, d) => setName(d.value)} />
        </Field>
        <Field label={R.domain} required>
          <Input value={domain} onChange={(_e, d) => setDomain(d.value)} />
        </Field>
        <Field label={R.source}>
          <Select value={source} onChange={(_e, d) => setSource(d.value)}>
            <Options labels={SOURCE_LABELS} />
          </Select>
        </Field>
        <Field label={R.minSeverity}>
          <Select value={minSeverity} onChange={(_e, d) => setMinSeverity(d.value)}>
            <Options labels={SEVERITY_LABELS} />
          </Select>
        </Field>
        <Field label={R.severity}>
          <Select value={severity} onChange={(_e, d) => setSeverity(d.value)}>
            <Options labels={SEVERITY_LABELS} />
          </Select>
        </Field>
        <Field label={R.threshold}>
          <Input
            type="number"
            min={1}
            max={1000}
            value={threshold}
            onChange={(_e, d) => setThreshold(d.value)}
          />
        </Field>
        <Field label={R.window}>
          <Input
            type="number"
            min={1}
            max={10080}
            value={windowMinutes}
            onChange={(_e, d) => setWindowMinutes(d.value)}
          />
        </Field>
        <Field label={R.cooldown}>
          <Input
            type="number"
            min={1}
            max={1440}
            value={cooldown}
            onChange={(_e, d) => setCooldown(d.value)}
          />
        </Field>
        <WriteError error={create.error} />
        {done ? <p className={styles.muted}>{R.done}</p> : null}
        <div>
          <Button appearance="primary" type="submit" disabled={!ready || create.isPending}>
            {create.isPending ? R.saving : R.submit}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function RuleList({ defaultDomain }: { readonly defaultDomain: string }): ReactElement {
  const styles = useStyles();
  const query = useAlertRules({});
  const disable = useDisableRule();
  if (query.isError) {
    return (
      <IncidentProblem
        error={query.error}
        title={R.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={R.loading} rows={3} />
      </div>
    );
  }
  if (!query.data.available) {
    return (
      <NotEnabledState
        what={STRINGS.notEnabled}
        testId="incidents-off"
        detail={`(${query.data.unavailable_reason ?? "incidents_unconfigured"})`}
      />
    );
  }
  const columns: readonly DataTableColumn<RuleView>[] = [
    { key: "rule", header: R.columns.rule, minWidth: "200px", render: (r) => r.display_name },
    { key: "source", header: R.columns.source, render: (r) => labelOf(SOURCE_LABELS, r.source) },
    {
      key: "domain",
      header: R.columns.domain,
      render: (r) => <span data-slot="entity-id">{r.domain_id}</span>,
    },
    {
      key: "severity",
      header: R.columns.severity,
      render: (r) => <SeverityText severity={r.severity} />,
    },
    {
      key: "threshold",
      header: R.columns.threshold,
      render: (r) => R.thresholdText(r.conditions.count_threshold, r.conditions.window_minutes),
    },
    {
      key: "enabled",
      header: R.columns.enabled,
      render: (r) => (
        <StatusPill
          label={r.enabled ? R.enabled : R.disabled}
          tone={r.enabled ? "success" : "neutral"}
        />
      ),
    },
    {
      key: "actions",
      header: R.columns.actions,
      render: (r) =>
        r.enabled ? (
          <Button
            size="small"
            disabled={disable.isPending}
            aria-label={`${R.disable} ${r.display_name}`}
            onClick={() => {
              disable.mutateAsync({ ruleId: r.alert_rule_id, etag: r.etag }).catch(() => {
                // Shown by WriteError from the mutation state.
              });
            }}
          >
            {R.disable}
          </Button>
        ) : (
          ""
        ),
    },
  ];
  return (
    <div className={styles.stack}>
      {query.data.items.length === 0 ? (
        <EmptyStateWithNext testId="empty-state" title={R.empty} nextText={R.createTitle} />
      ) : (
        <DataTable
          label={R.tableLabel}
          columns={columns}
          rows={query.data.items}
          getRowId={(r) => r.alert_rule_id}
          getRowProps={() => ({ "data-testid": "alert-rule-row" })}
        />
      )}
      <WriteError error={disable.error} />
      <CreateRuleForm defaultDomain={defaultDomain} />
    </div>
  );
}

/** Alert rules of the whole organization (customer-level configuration). */
export function AlertRulesPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate
      title={STRINGS.rulesTitle}
      summary={STRINGS.rulesSummary}
      data-testid="alert-rules-page"
    >
      <p className={styles.muted}>
        <Link className={styles.link} to={`/${INCIDENTS_ROUTE}`}>
          {STRINGS.back}
        </Link>
      </p>
      <RuleList defaultDomain={domainId} />
    </PageTemplate>
  );
}
