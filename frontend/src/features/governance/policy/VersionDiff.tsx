import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { DataTable, type DataTableColumn } from "../../../design-system";
import { IdOrText } from "../shared/ids";
import { POLICY_STRINGS } from "./policyStrings";
import { MODE_LABELS, RULE_KIND_LABELS, SEVERITY_LABELS, labelOf } from "./strings";
import type { PolicyDefinition, PolicyRule } from "./types";
import { diffPolicies, type PathChange, type RuleChange, type ValueChange } from "./ruleDiff";

const S = POLICY_STRINGS.diff;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  subheading: {
    margin: 0,
    fontSize: tokens.fontSizeBase300,
    fontWeight: tokens.fontWeightSemibold,
  },
  list: { margin: 0, paddingInlineStart: tokens.spacingHorizontalXL },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  rule: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalXS },
  code: { fontFamily: tokens.fontFamilyMonospace, overflowWrap: "anywhere" },
});

function shown(value: string | null): ReactElement {
  return value === null ? <>{S.notSet}</> : <IdOrText value={value} />;
}

function ruleLabel(rule: PolicyRule): string {
  return `${rule.rule_id} (${labelOf(RULE_KIND_LABELS, rule.kind)})`;
}

function ValueLine({
  label,
  change,
  map,
}: {
  readonly label: string;
  readonly change: ValueChange;
  readonly map?: Readonly<Record<string, string>>;
}): ReactElement {
  const text = (v: string | null): string => (v === null ? S.notSet : map ? labelOf(map, v) : v);
  return (
    <li>
      {label}: {S.from} {text(change.before)} {S.to} {text(change.after)}
    </li>
  );
}

function PathTable({
  label,
  changes,
}: {
  readonly label: string;
  readonly changes: readonly PathChange[];
}): ReactElement {
  const columns: readonly DataTableColumn<PathChange>[] = [
    {
      key: "path",
      header: S.pathColumn,
      render: (c) => <code>{c.path === "" ? "(value)" : c.path}</code>,
    },
    { key: "before", header: S.beforeColumn, render: (c) => shown(c.before) },
    { key: "after", header: S.afterColumn, render: (c) => shown(c.after) },
  ];
  return <DataTable label={label} columns={columns} rows={changes} getRowId={(c) => c.path} />;
}

function ChangedRule({ change }: { readonly change: RuleChange }): ReactElement {
  const styles = useStyles();
  return (
    <li className={styles.rule} data-testid="diff-changed-rule">
      <strong>{change.ruleId}</strong>
      {change.kind !== null || change.severity !== null ? (
        <ul className={styles.list}>
          {change.kind !== null ? (
            <ValueLine label={S.kindChange} change={change.kind} map={RULE_KIND_LABELS} />
          ) : null}
          {change.severity !== null ? (
            <ValueLine
              label={S.ruleSeverityChange}
              change={change.severity}
              map={SEVERITY_LABELS}
            />
          ) : null}
        </ul>
      ) : null}
      {change.appliesTo.length > 0 ? (
        <PathTable
          label={`${S.tableLabel(change.ruleId)}: ${S.appliesToChange}`}
          changes={change.appliesTo}
        />
      ) : null}
      {change.params.length > 0 ? (
        <PathTable
          label={`${S.tableLabel(change.ruleId)}: ${S.paramChange}`}
          changes={change.params}
        />
      ) : null}
    </li>
  );
}

export interface VersionDiffProps {
  readonly from: PolicyDefinition;
  readonly to: PolicyDefinition;
}

/** Structural diff of two versions of one policy: added, removed and changed rules. */
export function VersionDiff({ from, to }: VersionDiffProps): ReactElement {
  const styles = useStyles();
  const diff = diffPolicies(from, to);
  return (
    <section
      className={styles.stack}
      aria-labelledby="version-diff-heading"
      data-testid="version-diff"
    >
      <h3 id="version-diff-heading" className={styles.heading}>
        {S.heading(from.policy_version, to.policy_version)}
      </h3>
      {diff.identical ? (
        <p className={styles.muted} data-testid="diff-identical">
          {S.identical}
        </p>
      ) : (
        <>
          {diff.mode !== null || diff.severity !== null ? (
            <ul className={styles.list}>
              {diff.mode !== null ? (
                <ValueLine label={S.modeChange} change={diff.mode} map={MODE_LABELS} />
              ) : null}
              {diff.severity !== null ? (
                <ValueLine label={S.severityChange} change={diff.severity} map={SEVERITY_LABELS} />
              ) : null}
            </ul>
          ) : null}
          <div data-testid="diff-added">
            <h4 className={styles.subheading}>{S.added}</h4>
            {diff.added.length === 0 ? (
              <p className={styles.muted}>{S.none}</p>
            ) : (
              <ul className={styles.list}>
                {diff.added.map((r) => (
                  <li key={r.rule_id}>{ruleLabel(r)}</li>
                ))}
              </ul>
            )}
          </div>
          <div data-testid="diff-removed">
            <h4 className={styles.subheading}>{S.removed}</h4>
            {diff.removed.length === 0 ? (
              <p className={styles.muted}>{S.none}</p>
            ) : (
              <ul className={styles.list}>
                {diff.removed.map((r) => (
                  <li key={r.rule_id}>{ruleLabel(r)}</li>
                ))}
              </ul>
            )}
          </div>
          <div data-testid="diff-changed">
            <h4 className={styles.subheading}>{S.changed}</h4>
            {diff.changed.length === 0 ? (
              <p className={styles.muted}>{S.none}</p>
            ) : (
              <ul className={styles.list}>
                {diff.changed.map((c) => (
                  <ChangedRule key={c.ruleId} change={c} />
                ))}
              </ul>
            )}
          </div>
          <p className={styles.muted}>{S.unchangedCount(diff.unchangedCount)}</p>
        </>
      )}
    </section>
  );
}
