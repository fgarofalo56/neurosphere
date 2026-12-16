import { Button, Field, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { useSelectedDomain } from "../../../app/domain";
import type { ApiError } from "../../../api/index.js";
import {
  DataTable,
  EmptyStateWithNext,
  EntityName,
  ErrorState,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  type DataTableColumn,
} from "../../../design-system";
import { capabilityText, usePointCapabilities } from "./capabilities";
import {
  useBindings,
  useGovernanceStatus,
  usePolicy,
  usePolicyVersions,
  usePublishPolicy,
  useRetirePolicy,
} from "./data";
import { IdOrText } from "../shared/ids";
import { PolicyProblem, statusTone } from "./PoliciesPage";
import { policySentence } from "./policy-sentence";
import {
  GOVPOLICY_POLICY_PARAM,
  GOVPOLICY_VERSION_PARAM,
  actionIntentHref,
  policiesHref,
  policyEditHref,
  policyHref,
} from "./paths";
import { ACTIONS_PATH } from "../../actions/paths";
import { POLICY_STRINGS, refusalText } from "./policyStrings";
import {
  BINDING_STATE_LABELS,
  MODE_LABELS,
  POINT_LABELS,
  POLICY_STATUS_LABELS,
  RULE_KIND_LABELS,
  SEVERITY_LABELS,
  SHARED_STRINGS,
  UNKNOWN,
  countText,
  labelOf,
} from "./strings";
import { isKnownRuleKind } from "./types";
import type { ActionView, BindingView, PolicyRule, PolicyView, RuleKindStatusView } from "./types";
import { VersionDiff } from "./VersionDiff";
import { leafPaths } from "./ruleDiff";

const S = POLICY_STRINGS;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  facts: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
    "& dd": { margin: 0, overflowWrap: "anywhere" },
  },
  row: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "end",
    gap: tokens.spacingHorizontalM,
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  warning: {
    margin: 0,
    padding: tokens.spacingVerticalS,
    borderLeft: `4px solid ${tokens.colorPaletteYellowBorder2}`,
    backgroundColor: tokens.colorPaletteYellowBackground1,
    color: tokens.colorNeutralForeground1,
  },
  list: { margin: 0, paddingInlineStart: tokens.spacingHorizontalXL },
  sentence: { margin: 0, fontWeight: tokens.fontWeightSemibold },
});

/** One key per click: 16 to 128 characters of `[A-Za-z0-9._:-]`, never stored or shown. */
export function newStageKey(stage: "publish" | "retire"): string {
  return `ns-policy-${stage}-${crypto.randomUUID()}`;
}

function parseVersion(raw: string | null): number | undefined {
  if (raw === null || !/^\d{1,9}$/.test(raw)) return undefined;
  return Number(raw);
}

function Facts({ view }: { readonly view: PolicyView }): ReactElement {
  const styles = useStyles();
  const F = S.page.facts;
  const p = view.policy;
  return (
    <dl className={styles.facts} data-testid="policy-facts">
      <dt>{F.name}</dt>
      <dd>{p.display_name || UNKNOWN}</dd>
      <dt>{F.policyId}</dt>
      <dd>
        <span data-slot="entity-id">{p.policy_id}</span>
      </dd>
      <dt>{F.status}</dt>
      <dd>
        <StatusPill
          label={labelOf(POLICY_STATUS_LABELS, p.status)}
          tone={statusTone(p.status)}
          testId="policy-status"
        />
      </dd>
      <dt>{F.mode}</dt>
      <dd>{labelOf(MODE_LABELS, p.mode)}</dd>
      <dt>{F.severity}</dt>
      <dd>{labelOf(SEVERITY_LABELS, p.severity)}</dd>
      <dt>{F.version}</dt>
      <dd>{`v${countText(p.policy_version)}`}</dd>
      <dt>{F.digest}</dt>
      <dd>{view.policy_digest || UNKNOWN}</dd>
      <dt>{F.published}</dt>
      <dd>{p.published_at ?? UNKNOWN}</dd>
    </dl>
  );
}

function RuleCard({
  rule,
  kinds,
  policyName,
}: {
  readonly rule: PolicyRule;
  readonly kinds: readonly RuleKindStatusView[];
  readonly policyName: string;
}): ReactElement {
  const styles = useStyles();
  const R = S.rules;
  const known = isKnownRuleKind(rule.kind);
  const unavailable = kinds.find(
    (k) => k.kind === rule.kind && k.status === "evaluator_unavailable",
  );
  const params = [...leafPaths(rule.params)];
  const applies = [...leafPaths(rule.applies_to ?? {})];
  return (
    <Panel title={rule.rule_id} level={3} testId="rule-card">
      <p data-testid="rule-sentence" className={styles.sentence}>
        {policySentence(rule, { name: policyName })}
      </p>
      <dl className={styles.facts}>
        <dt>{R.kind}</dt>
        <dd>{labelOf(RULE_KIND_LABELS, rule.kind)}</dd>
        <dt>{R.severity}</dt>
        <dd>
          {rule.severity === null || rule.severity === undefined
            ? UNKNOWN
            : labelOf(SEVERITY_LABELS, rule.severity)}
        </dd>
        <dt>{R.appliesTo}</dt>
        <dd>
          {applies.length === 0 ? (
            R.appliesToAll
          ) : (
            <ul className={styles.list}>
              {applies.map(([path, value]) => (
                <li key={path}>
                  {path}: <IdOrText value={value} />
                </li>
              ))}
            </ul>
          )}
        </dd>
        {params.length === 0 ? (
          <>
            <dt>{R.params}</dt>
            <dd>{R.noParams}</dd>
          </>
        ) : (
          params.map(([path, value]) => <ParamField key={path} path={path} value={value} />)
        )}
      </dl>
      {known ? null : (
        <p className={styles.muted} data-testid="rule-read-only">
          {R.unknownKindNote(rule.kind)} {SHARED_STRINGS.noEditor}.
        </p>
      )}
      {unavailable === undefined ? null : (
        <p className={styles.warning} data-testid="rule-unavailable">
          {R.unavailableWarning(rule.kind, unavailable.reason)}
        </p>
      )}
    </Panel>
  );
}

function ParamField({
  path,
  value,
}: {
  readonly path: string;
  readonly value: string;
}): ReactElement {
  return (
    <>
      <dt>{path}</dt>
      <dd>
        <IdOrText value={value} />
      </dd>
    </>
  );
}

function BindingsSection({
  domainId,
  policyId,
}: {
  readonly domainId: string;
  readonly policyId: string;
}): ReactElement {
  const styles = useStyles();
  const B = S.bindings;
  const query = useBindings({ domainId, policyId });
  const { table, source } = usePointCapabilities();
  let body: ReactElement;
  if (query.isError) {
    body = (
      <PolicyProblem error={query.error} what={B.failed} onRetry={() => void query.refetch()} />
    );
  } else if (query.isPending) {
    body = (
      <div aria-busy="true">
        <LoadingState label="Loading" rows={2} />
      </div>
    );
  } else if (query.data.items.length === 0) {
    body = (
      <div data-testid="bindings-empty">
        <EmptyStateWithNext title={B.none} next={{ label: B.noneNext, to: ACTIONS_PATH }} />
      </div>
    );
  } else {
    const columns: readonly DataTableColumn<BindingView>[] = [
      {
        key: "point",
        header: B.columns.point,
        render: (b) => labelOf(POINT_LABELS, b.binding.point),
      },
      {
        key: "target",
        header: B.columns.target,
        render: (b) =>
          b.binding.target?.canonical_id === undefined ? (
            B.noTarget
          ) : (
            <EntityName id={b.binding.target.canonical_id} kind={b.binding.target.entity_type} />
          ),
      },
      { key: "mode", header: B.columns.mode, render: (b) => labelOf(MODE_LABELS, b.binding.mode) },
      {
        key: "state",
        header: B.columns.state,
        render: (b) => labelOf(BINDING_STATE_LABELS, b.binding.state),
      },
      {
        key: "capability",
        header: B.columns.capability,
        minWidth: "280px",
        render: (b) => capabilityText(b.binding.point, table),
      },
    ];
    body = (
      <>
        <DataTable
          label={B.tableLabel}
          columns={columns}
          rows={query.data.items}
          getRowId={(b) => b.binding.binding_id}
          getRowProps={(b) => ({ "data-testid": `binding-row-${b.binding.point}` })}
        />
        {source === "fallback" ? <p className={styles.muted}>{B.fallbackNote}</p> : null}
      </>
    );
  }
  return (
    <Panel title={S.page.bindingsHeading} testId="bindings-panel">
      {body}
    </Panel>
  );
}

function VersionsSection({
  domainId,
  policyId,
  shown,
}: {
  readonly domainId: string;
  readonly policyId: string;
  readonly shown: number;
}): ReactElement {
  const styles = useStyles();
  const V = S.versions;
  const [, setParams] = useSearchParams();
  const query = usePolicyVersions({ domainId, policyId });
  const [fromSel, setFromSel] = useState<number | undefined>(undefined);
  const [toSel, setToSel] = useState<number | undefined>(undefined);
  if (query.isError) {
    return (
      <Panel title={S.page.versionsHeading}>
        <PolicyProblem error={query.error} what={S.page.loadFailed} />
      </Panel>
    );
  }
  if (query.isPending) {
    return (
      <Panel title={S.page.versionsHeading}>
        <div aria-busy="true">
          <LoadingState label="Loading" rows={2} />
        </div>
      </Panel>
    );
  }
  const versions = [...query.data.items].sort(
    (a, b) => a.policy.policy_version - b.policy.policy_version,
  );
  const last = versions.at(-1);
  const prev = versions.at(-2);
  const from = fromSel ?? prev?.policy.policy_version;
  const to = toSel ?? last?.policy.policy_version;
  const fromView = versions.find((v) => v.policy.policy_version === from);
  const toView = versions.find((v) => v.policy.policy_version === to);
  const columns: readonly DataTableColumn<PolicyView>[] = [
    {
      key: "version",
      header: V.columns.version,
      render: (v) =>
        `v${v.policy.policy_version}${v.policy.policy_version === shown ? ` (${V.current})` : ""}`,
    },
    {
      key: "status",
      header: V.columns.status,
      render: (v) => labelOf(POLICY_STATUS_LABELS, v.policy.status),
    },
    {
      key: "rules",
      header: V.columns.rules,
      render: (v) => countText(Array.isArray(v.policy.rules) ? v.policy.rules.length : undefined),
    },
    {
      key: "open",
      header: V.columns.open,
      render: (v) => (
        <Link to={policyHref(domainId, policyId, v.policy.policy_version)} className={styles.link}>
          {V.open(v.policy.policy_version)}
        </Link>
      ),
    },
  ];
  const options = versions.map((v) => (
    <option key={v.policy.policy_version} value={String(v.policy.policy_version)}>
      {V.versionOption(v.policy.policy_version, labelOf(POLICY_STATUS_LABELS, v.policy.status))}
    </option>
  ));
  let diff: ReactElement;
  if (versions.length < 2) {
    diff = <p className={styles.muted}>{V.compareNeedTwo}</p>;
  } else if (fromView === undefined || toView === undefined || from === to) {
    diff = <p className={styles.muted}>{V.compareSame}</p>;
  } else {
    diff = <VersionDiff from={fromView.policy} to={toView.policy} />;
  }
  return (
    <Panel title={S.page.versionsHeading} testId="versions-panel">
      <div className={styles.stack}>
        <Field label={S.page.versionSwitcher}>
          <Select
            value={String(shown)}
            data-testid="version-switcher"
            onChange={(_e, d) =>
              setParams((prevParams) => {
                const next = new URLSearchParams(prevParams);
                next.set(GOVPOLICY_VERSION_PARAM, d.value);
                return next;
              })
            }
          >
            {options}
          </Select>
        </Field>
        <DataTable
          label={V.tableLabel}
          columns={columns}
          rows={versions}
          getRowId={(v) => String(v.policy.policy_version)}
        />
        <h3 style={{ margin: 0, fontSize: tokens.fontSizeBase300 }}>{V.compareHeading}</h3>
        {versions.length >= 2 ? (
          <div className={styles.row}>
            <Field label={V.compareFrom}>
              <Select
                value={String(from)}
                data-testid="diff-from"
                onChange={(_e, d) => setFromSel(Number(d.value))}
              >
                {options}
              </Select>
            </Field>
            <Field label={V.compareTo}>
              <Select
                value={String(to)}
                data-testid="diff-to"
                onChange={(_e, d) => setToSel(Number(d.value))}
              >
                {options}
              </Select>
            </Field>
          </div>
        ) : null}
        {diff}
      </div>
    </Panel>
  );
}

function IntentResult({
  view,
  status,
}: {
  readonly view: ActionView;
  readonly status: string;
}): ReactElement {
  const styles = useStyles();
  const T = S.stage;
  const intent = view.intent;
  return (
    <section
      className={styles.stack}
      aria-labelledby="stage-result-heading"
      data-testid="stage-result"
    >
      <h3 id="stage-result-heading" style={{ margin: 0, fontSize: tokens.fontSizeBase300 }}>
        {T.resultHeading}
      </h3>
      <dl className={styles.facts}>
        <dt>{T.state}</dt>
        <dd data-testid="intent-state">{intent.state}</dd>
        <dt>{T.kind}</dt>
        <dd data-testid="intent-kind">{intent.action_kind}</dd>
        <dt>{T.target}</dt>
        <dd data-testid="intent-target">
          <EntityName id={intent.target.canonical_id} kind={intent.target.entity_type} />
        </dd>
        <dt>{T.version}</dt>
        <dd data-testid="intent-version">{intent.target_version}</dd>
        {intent.status_reason === null || intent.status_reason === undefined ? null : (
          <>
            <dt>{T.reason}</dt>
            <dd data-testid="intent-reason">{intent.status_reason}</dd>
          </>
        )}
      </dl>
      {view.advisory ? (
        <p className={styles.muted} data-testid="intent-advisory">
          {T.advisory}
        </p>
      ) : null}
      <p className={styles.muted} data-testid="stage-status-line">
        {T.statusLine(status)}
      </p>
      <Link to={actionIntentHref(intent.intent_id)} className={styles.link}>
        {T.openAction}
      </Link>
    </section>
  );
}

function StageError({ error }: { readonly error: ApiError }): ReactElement {
  const T = S.stage;
  const reason = error.problem?.reason;
  const detail = error.problem?.detail;
  if (error.code === "forbidden") {
    return (
      <ErrorState
        testId="stage-error"
        tone="warning"
        title={T.failedHeading}
        message={T.forbidden}
      />
    );
  }
  return (
    <ErrorState
      testId="stage-error"
      title={T.failedHeading}
      message={
        <>
          {reason === undefined ? T.failedGeneric : refusalText(reason)}
          {reason === undefined ? null : (
            <>
              {" "}
              {T.reasonCode}: <code>{reason}</code>.
            </>
          )}
          {detail !== undefined && detail !== reason ? ` ${detail}` : ""}
        </>
      }
    />
  );
}

function StageSection({
  domainId,
  view,
}: {
  readonly domainId: string;
  readonly view: PolicyView;
}): ReactElement {
  const styles = useStyles();
  const T = S.stage;
  const publish = usePublishPolicy();
  const retire = useRetirePolicy();
  const [result, setResult] = useState<ActionView | null>(null);
  const policy = view.policy;
  const busy = publish.isPending || retire.isPending;
  const error = publish.error ?? retire.error;
  const run = (stage: "publish" | "retire"): void => {
    const mutation = stage === "publish" ? publish : retire;
    const other = stage === "publish" ? retire : publish;
    other.reset();
    setResult(null);
    mutation.mutate(
      {
        domainId,
        policyId: policy.policy_id,
        body: {
          version: policy.policy_version,
          idempotency_key: newStageKey(stage),
          channel: "button",
        },
      },
      { onSuccess: (data) => setResult(data) },
    );
  };
  return (
    <Panel title={S.page.actionsHeading} testId="stage-panel">
      <div className={styles.stack}>
        {view.publish_refusals.length > 0 && policy.status === "draft" ? (
          <section aria-labelledby="refusals-heading" data-testid="publish-refusals">
            <h3 id="refusals-heading" style={{ margin: 0, fontSize: tokens.fontSizeBase300 }}>
              {T.refusalHeading}
            </h3>
            <ul className={styles.list} aria-label={T.refusalsLabel}>
              {view.publish_refusals.map((r) => (
                <li key={`${r.reason}${r.pointer}`}>
                  {refusalText(r.reason)} {T.reasonCode}: <code>{r.reason}</code>. {T.pointer}:{" "}
                  <code>{r.pointer}</code>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        <div className={styles.row}>
          {policy.status === "draft" ? (
            <Button appearance="primary" disabled={busy} onClick={() => run("publish")}>
              {busy ? T.pending : T.publish}
            </Button>
          ) : null}
          {policy.status === "published" ? (
            <Button disabled={busy} onClick={() => run("retire")}>
              {busy ? T.pending : T.retire}
            </Button>
          ) : null}
        </div>
        <p className={styles.muted}>
          {policy.status === "draft"
            ? T.publishHint
            : policy.status === "published"
              ? T.retireHint
              : T.readOnlyNote}
        </p>
        {error === null ? null : <StageError error={error} />}
        {result === null ? null : <IntentResult view={result} status={policy.status} />}
      </div>
    </Panel>
  );
}

function PolicyBody({
  domainId,
  policyId,
  version,
}: {
  readonly domainId: string;
  readonly policyId: string;
  readonly version: number | undefined;
}): ReactElement {
  const styles = useStyles();
  const query = usePolicy({ domainId, policyId, version });
  const versions = usePolicyVersions({ domainId, policyId });
  const status = useGovernanceStatus({});
  if (query.isError) {
    if (query.error.status === 404) {
      return (
        <div data-testid="policy-not-found">
          <EmptyStateWithNext
            title={S.page.notFound}
            next={{ label: S.page.backToList, to: policiesHref(domainId) }}
          />
        </div>
      );
    }
    return (
      <PolicyProblem
        error={query.error}
        what={S.page.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="policy-loading">
        <LoadingState label="Loading" rows={5} />
      </div>
    );
  }
  const view = query.data;
  const policy = view.policy;
  const latest = (versions.data?.items ?? []).reduce<PolicyView | undefined>(
    (best, v) =>
      best === undefined || v.policy.policy_version > best.policy.policy_version ? v : best,
    undefined,
  );
  const editable = latest !== undefined && latest.policy.status === "draft";
  const kinds = status.data?.rule_kinds ?? [];
  return (
    <div className={styles.stack}>
      <Panel title={S.page.summaryHeading} testId="summary-panel">
        <Facts view={view} />
        {editable ? (
          <p>
            <Link to={policyEditHref(domainId, policyId)} className={styles.link}>
              {S.page.editDraft}
            </Link>
          </p>
        ) : null}
      </Panel>
      <Panel title={S.page.rulesHeading} testId="rules-panel">
        {Array.isArray(policy.rules) && policy.rules.length > 0 ? (
          <div className={styles.stack}>
            {policy.rules.map((r) => (
              <RuleCard key={r.rule_id} rule={r} kinds={kinds} policyName={policy.display_name} />
            ))}
          </div>
        ) : (
          <p className={styles.muted}>{S.rules.none}</p>
        )}
      </Panel>
      <VersionsSection domainId={domainId} policyId={policyId} shown={policy.policy_version} />
      <BindingsSection domainId={domainId} policyId={policyId} />
      <StageSection domainId={domainId} view={view} />
    </div>
  );
}

export function PolicyPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const [params] = useSearchParams();
  const policyId = params.get(GOVPOLICY_POLICY_PARAM)?.trim() ?? "";
  const version = parseVersion(params.get(GOVPOLICY_VERSION_PARAM));
  let content: ReactElement;
  if (domainId === "") {
    content = (
      <div data-testid="domain-required">
        <EmptyStateWithNext title={S.page.domainRequired} nextText={S.page.domainNext} />
      </div>
    );
  } else if (policyId === "") {
    content = (
      <div data-testid="policy-required">
        <EmptyStateWithNext
          title={S.page.policyRequired}
          next={{ label: S.page.backToList, to: policiesHref(domainId) }}
        />
      </div>
    );
  } else {
    content = (
      <PolicyBody
        key={`${domainId}/${policyId}`}
        domainId={domainId}
        policyId={policyId}
        version={version}
      />
    );
  }
  return (
    <PageTemplate
      title={S.page.title}
      summary={S.page.description}
      actions={
        domainId === "" ? undefined : (
          <Link to={policiesHref(domainId)} style={{ fontWeight: 600 }}>
            {S.page.backToList}
          </Link>
        )
      }
    >
      {content}
    </PageTemplate>
  );
}
