import {
  Button,
  Checkbox,
  Field,
  Input,
  Select,
  Textarea,
  makeStyles,
  mergeClasses,
  shorthands,
  tokens,
} from "@fluentui/react-components";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactElement } from "react";
import {
  DataTable,
  EntityName,
  LoadingState,
  PageTemplate,
  StatusPill,
  type StatusTone,
} from "../../../design-system";
import type { ApiError } from "../../../api/index.js";
import { ChangeConfirmDialog } from "../../governed-change";
import { useSandboxStore } from "../../sandbox/store";
import { QueryErrorState, changeErrorText } from "../shared/AdminStates";
import { CredentialReferenceField } from "./CredentialReferenceField";
import {
  EMPTY_CREDENTIAL,
  credentialProblem,
  describeReference,
  fromReference,
  offeredKinds,
  toReference,
  type CredentialDraft,
} from "./credentialReference";
import {
  CONNECTORS_KEY,
  SOURCES_STATUS_KEY,
  useConnectorAction,
  useConnectors,
  useCreateConnector,
  useGrantWorkerAccess,
  useInvalidate,
  useReadConnector,
  useReadableDomains,
  useReplaceConnector,
  useSourcesAdminStatus,
  type ConnectorAction,
} from "./hooks";
import { CONNECTOR_STRINGS as S, SOURCE_STRINGS as SS } from "./strings";
import {
  CONNECTOR_KINDS,
  type ConnectorConfigBody,
  type ConnectorKind,
  type ConnectorRunRow,
  type ConnectorView,
  type RunState,
  type SettingScalar,
  type SourceName,
  type SourceState,
  type SourceStatusRow,
  type SourcesAdminStatus,
} from "./types";

const SOURCE_ORDER: readonly SourceName[] = [
  "foundry",
  "apim_gateway",
  "billing",
  "azure_monitor_telemetry",
];
const SOURCE_KIND: Readonly<Record<string, ConnectorKind>> = SS.connectKind;
const STATE_TONE: Readonly<Record<SourceState, StatusTone>> = {
  not_connected: "neutral",
  connected_no_data: "info",
  connected: "success",
  failing: "danger",
};
const RUN_TONE: Readonly<Record<RunState, StatusTone>> = {
  ok: "success",
  partial: "warning",
  failed: "danger",
  idle: "info",
  not_configured: "neutral",
};

/** Time and the words of one status, never colour alone. */
function SuccessTime({ at }: { readonly at: string | null }): ReactElement {
  return at === null ? <span>{SS.noSuccess}</span> : <time dateTime={at}>{at}</time>;
}

const FEED_ROW = 30;
const FEED_WIDTH = 320;
const FEED_HUB_X = 268;

/** Which way each source's line is drawn: a working feed, a failing (broken) one, or a gap. */
function feedKind(row: SourceStatusRow | undefined): "ok" | "broken" | "none" {
  if (row === undefined) return "none";
  if (row.state === "failing") return "broken";
  return row.state === "connected" || row.state === "connected_no_data" ? "ok" : "none";
}

/**
 * Decorative picture of the four sources feeding the estate: a working source is a solid line, a
 * failing one a broken line, one that is not connected a faint dotted line. The cards below say
 * the same in words and carry the fix action, so the picture is hidden from assistive technology
 * and nothing in it moves.
 */
function SourceFeeds({
  byName,
}: {
  readonly byName: ReadonlyMap<SourceName, SourceStatusRow>;
}): ReactElement {
  const height = SOURCE_ORDER.length * FEED_ROW;
  const hubY = height / 2;
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="100%"
      viewBox={`0 0 ${FEED_WIDTH} ${height}`}
      style={{ maxWidth: 420, height: "auto" }}
      data-testid="source-feeds"
    >
      {SOURCE_ORDER.map((name, i) => {
        const kind = feedKind(byName.get(name));
        const y = i * FEED_ROW + FEED_ROW / 2;
        const stroke =
          kind === "ok"
            ? tokens.colorStatusSuccessForeground1
            : kind === "broken"
              ? tokens.colorStatusDangerForeground1
              : tokens.colorNeutralStroke1;
        return (
          <g key={name} data-feed={kind}>
            <path
              d={`M 10 ${y} C 150 ${y}, 150 ${hubY}, ${FEED_HUB_X - 14} ${hubY}`}
              fill="none"
              stroke={stroke}
              strokeWidth="2"
              strokeDasharray={kind === "broken" ? "6 5" : kind === "none" ? "2 4" : undefined}
            />
            {kind === "broken" ? (
              <circle cx="150" cy={(y + hubY) / 2} r="4" fill="none" stroke={stroke} />
            ) : null}
          </g>
        );
      })}
      <circle
        cx={FEED_HUB_X}
        cy={hubY}
        r="14"
        fill={tokens.colorNeutralBackground1}
        stroke={tokens.colorNeutralStroke1}
      />
    </svg>
  );
}

const useCardStyles = makeStyles({
  list: {
    listStyle: "none",
    margin: 0,
    padding: 0,
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
    gap: tokens.spacingHorizontalM,
  },
  card: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
    padding: tokens.spacingHorizontalL,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusLarge,
    backgroundColor: tokens.colorNeutralBackground1,
  },
  cardFailing: {
    ...shorthands.borderColor(tokens.colorStatusDangerBorder1),
    backgroundColor: tokens.colorStatusDangerBackground1,
  },
  cardHead: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
    rowGap: tokens.spacingVerticalXS,
  },
  cardName: { fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase400 },
  meta: { color: tokens.colorNeutralForeground2 },
  steps: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
    padding: tokens.spacingHorizontalL,
    border: `${tokens.strokeWidthThin} dashed ${tokens.colorNeutralStroke1}`,
    borderRadius: tokens.borderRadiusLarge,
  },
  stepList: { margin: 0, paddingInlineStart: tokens.spacingHorizontalXL },
});

/** The first-run state: shown on a real tenant with zero or one source connected. */
function FirstRunSteps({
  connected,
  total,
  onStart,
}: {
  readonly connected: number;
  readonly total: number;
  readonly onStart: () => void;
}): ReactElement {
  const styles = useCardStyles();
  return (
    <section className={styles.steps} aria-labelledby="first-run-title" data-testid="first-run">
      <h2 id="first-run-title">{SS.firstRun.title}</h2>
      <p data-testid="first-run-progress">{SS.firstRun.progress(connected, total)}</p>
      <ol className={styles.stepList}>
        {SS.firstRun.steps.map((step) => (
          <li key={step.title}>
            <strong>{step.title}</strong> {step.effect}
          </li>
        ))}
      </ol>
      <div>
        <Button appearance="primary" onClick={onStart}>
          {SS.firstRun.start}
        </Button>
      </div>
    </section>
  );
}

/** The "First sources" panel: the four sources as cards, their state, and a Connect action per kind. */
function FirstSourcesPanel({
  status,
  statusFailed,
  statusLoading,
  onConnect,
}: {
  readonly status: SourcesAdminStatus | undefined;
  readonly statusFailed: boolean;
  readonly statusLoading: boolean;
  readonly onConnect: (kind: ConnectorKind) => void;
}): ReactElement {
  const styles = useCardStyles();
  const sandbox = useSandboxStore((s) => s.enabled);
  const byName = new Map<SourceName, SourceStatusRow>(
    (status?.sources ?? []).map((r) => [r.source, r]),
  );
  const connected = (status?.sources ?? []).filter(
    (r) => r.state === "connected" || r.state === "connected_no_data",
  ).length;
  const firstRun = !sandbox && status !== undefined && connected <= 1;
  return (
    <section
      aria-labelledby="first-sources-title"
      id="first-sources"
      data-testid="first-sources-panel"
    >
      <h2 id="first-sources-title">{SS.panelTitle}</h2>
      <p>{SS.panelIntro}</p>
      {statusFailed ? <p data-testid="status-unavailable-note">{SS.statusNote}</p> : null}
      {firstRun ? (
        <FirstRunSteps
          connected={connected}
          total={SOURCE_ORDER.length}
          onStart={() => onConnect("foundry_discovery")}
        />
      ) : null}
      <SourceFeeds byName={byName} />
      <ul className={styles.list} aria-label={SS.panelTitle}>
        {SOURCE_ORDER.map((n) => {
          const row = byName.get(n);
          const kind = SOURCE_KIND[n];
          const reason = row === undefined ? null : SS.reasonText(row.reason ?? null, kind ?? null);
          return (
            <li
              key={n}
              className={mergeClasses(styles.card, row?.state === "failing" && styles.cardFailing)}
              data-testid={`source-row-${n}`}
            >
              <div className={styles.cardHead}>
                <span className={styles.cardName}>{SS.sources[n]}</span>
                {row !== undefined ? (
                  <StatusPill label={SS.state[row.state]} tone={STATE_TONE[row.state]} />
                ) : statusLoading ? (
                  <span data-testid="status-loading">
                    <StatusPill label={SS.statusLoading} tone="pending" />
                  </span>
                ) : (
                  <span>{statusFailed ? SS.statusUnavailable : SS.statusNotReported}</span>
                )}
              </div>
              {reason === null ? null : <div>{reason}</div>}
              <div className={styles.meta}>
                {row === undefined ? null : <SuccessTime at={row.last_success_at} />}
              </div>
              <details>
                <summary>{SS.headers.access}</summary>
                <span>{SS.access[n]}</span>
              </details>
              <div>
                {kind === undefined ? (
                  <span>{SS.notAvailableAction}</span>
                ) : (
                  <Button
                    size="small"
                    appearance="primary"
                    aria-label={SS.connectLabel(SS.sources[n])}
                    onClick={() => onConnect(kind)}
                  >
                    {SS.connect}
                  </Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** The `worker_domain_access_missing` run reason and what the page can do about it. */
const WORKER_ACCESS_REASON = "worker_domain_access_missing";

interface WorkerAccessAction {
  readonly domainNames: string;
  /** The caller holds `policy.manage` on every domain of the connector. */
  readonly canGrant: boolean;
  readonly granting: boolean;
  readonly onGrant: () => void;
}

interface GrantNote {
  readonly ok: boolean;
  readonly text: string;
}

/** Run status of one connector kind, in words. */
function RunStatusCell({
  run,
  kind,
  statusFailed,
  statusLoading,
  workerAccess,
}: {
  readonly run: ConnectorRunRow | undefined;
  readonly kind: string;
  readonly statusFailed: boolean;
  readonly statusLoading: boolean;
  readonly workerAccess: WorkerAccessAction;
}): ReactElement {
  if (statusLoading) {
    return (
      <span data-testid="run-status-loading">
        <StatusPill label={SS.statusLoading} tone="pending" />
      </span>
    );
  }
  if (statusFailed) return <span>{SS.statusColumnUnavailable}</span>;
  if (run === undefined) return <span>{SS.noRunStatus}</span>;
  const missing = run.reason === WORKER_ACCESS_REASON;
  const reason = missing
    ? S.workerAccess.missing(workerAccess.domainNames)
    : SS.reasonText(run.reason, kind);
  return (
    <div data-testid="run-status">
      <StatusPill label={SS.runState[run.state]} tone={RUN_TONE[run.state]} />
      <div>
        <SuccessTime at={run.last_success_at} />
      </div>
      {reason === null ? null : <div data-testid="run-reason">{reason}</div>}
      {missing ? (
        workerAccess.canGrant ? (
          <Button
            size="small"
            appearance="primary"
            disabled={workerAccess.granting}
            onClick={workerAccess.onGrant}
          >
            {S.workerAccess.grant}
          </Button>
        ) : (
          <div data-testid="worker-access-needs-policy-manage">
            {S.workerAccess.needsPolicyManage}
          </div>
        )
      ) : null}
    </div>
  );
}

const SLUG = /^[a-z0-9][a-z0-9._-]{0,63}$/;
const SETTING_NAME = /^[a-z][a-z0-9_]{0,63}$/;

/** Parses name=value lines into bounded scalars, or undefined when a line is malformed. */
export function parseSettings(text: string): Record<string, SettingScalar> | undefined {
  const out: Record<string, SettingScalar> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (line === "") continue;
    const at = line.indexOf("=");
    if (at < 1) return undefined;
    const name = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim();
    if (!SETTING_NAME.test(name) || value.length > 512) return undefined;
    if (value === "true") out[name] = true;
    else if (value === "false") out[name] = false;
    else if (/^-?\d{1,15}$/.test(value)) out[name] = Number(value);
    else out[name] = value;
  }
  return out;
}

export function settingsToText(settings: Readonly<Record<string, SettingScalar>>): string {
  return Object.entries(settings)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join("\n");
}

interface Form {
  readonly connectorId: string;
  readonly kind: ConnectorKind;
  readonly domainIds: readonly string[];
  readonly settingsText: string;
  readonly credential: CredentialDraft;
  readonly enabled: boolean;
}

const EMPTY_FORM: Form = {
  connectorId: "",
  kind: "gateway_poll",
  domainIds: [],
  settingsText: "",
  credential: EMPTY_CREDENTIAL,
  enabled: true,
};

type Dialogs =
  | { readonly kind: "create" }
  | { readonly kind: "replace"; readonly view: ConnectorView; readonly etag: string | undefined }
  | {
      readonly kind: "action";
      readonly view: ConnectorView;
      readonly action: ConnectorAction;
      readonly etag: string | undefined;
    };

function ConnectorsBody(): ReactElement {
  const [kindFilter, setKindFilter] = useState("");
  const query = useConnectors(kindFilter === "" ? undefined : kindFilter);
  const domains = useReadableDomains();
  const create = useCreateConnector();
  const replace = useReplaceConnector();
  const act = useConnectorAction();
  const read = useReadConnector();
  const sourceStatus = useSourcesAdminStatus();
  const invalidate = useInvalidate(CONNECTORS_KEY);
  const [dialog, setDialog] = useState<Dialogs | null>(null);
  const [form, setForm] = useState<Form>(EMPTY_FORM);
  const [done, setDone] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<readonly string[]>([]);
  const grant = useGrantWorkerAccess();
  const queryClient = useQueryClient();
  const [grantNote, setGrantNote] = useState<GrantNote | null>(null);

  const closeDialog = (): void => {
    setDialog(null);
    create.reset();
    replace.reset();
    act.reset();
  };
  const finish = (what: string, view?: ConnectorView): void => {
    setDone(S.done(what));
    setWarnings(view?.warnings ?? []);
    setDialog(null);
    void invalidate();
  };
  const readable = domains.data?.data.items ?? [];
  const domainName = (id: string): string =>
    readable.find((d) => d.domain_id === id)?.display_name ?? id;
  const holdsPolicyManage = (ids: readonly string[]): boolean =>
    ids.length > 0 &&
    ids.every((id) =>
      (readable.find((d) => d.domain_id === id)?.permissions ?? []).includes("policy.manage"),
    );
  /** Grants the worker access to the connector's domains; the API checks policy.manage itself. */
  const grantWorker = async (connectorId: string, automatic: boolean): Promise<void> => {
    setGrantNote(null);
    try {
      await grant.mutateAsync(connectorId);
      setGrantNote({ ok: true, text: S.workerAccess.granted });
      void invalidate();
      void queryClient.invalidateQueries({ queryKey: [SOURCES_STATUS_KEY] });
    } catch (caught) {
      const lead = automatic ? S.workerAccess.autoGrantFailed : S.workerAccess.grantFailed;
      setGrantNote({ ok: false, text: `${lead} ${changeErrorText(caught as ApiError)}` });
    }
  };
  /** After a create or an enable: leave the connector working when the caller is allowed to. */
  const finishAndGrant = async (what: string, view: ConnectorView): Promise<void> => {
    finish(what, view);
    setGrantNote(null);
    if (view.enabled && view.status !== "retired" && holdsPolicyManage(view.domain_ids)) {
      await grantWorker(view.connector_id, true);
    }
  };
  const openRead = (view: ConnectorView, next: (etag: string | undefined) => Dialogs): void => {
    closeDialog();
    setDone(null);
    read.mutate(view.connector_id, { onSuccess: (r) => setDialog(next(r.etag)) });
  };

  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="loading-state">
        <LoadingState label={S.loading} rows={4} />
      </div>
    );
  }
  const items = query.data.data.items;
  const settings = parseSettings(form.settingsText);
  const credentialClear =
    form.credential.kind === "none" || credentialProblem(form.credential) === undefined;
  const formValid =
    SLUG.test(form.connectorId.trim()) &&
    form.domainIds.length > 0 &&
    settings !== undefined &&
    credentialClear;

  const body = (): ConnectorConfigBody | undefined =>
    settings === undefined
      ? undefined
      : {
          schema_version: "1.0.0",
          connector_id: form.connectorId.trim(),
          connector_kind: form.kind,
          domain_ids: form.domainIds,
          settings,
          credential: toReference(form.credential),
          enabled: form.enabled,
        };

  const controls = (idLocked: boolean): ReactElement => (
    <>
      <Field label={S.fields.id} required>
        <Input
          disabled={idLocked}
          value={form.connectorId}
          onChange={(_e, d) => setForm({ ...form, connectorId: d.value })}
        />
      </Field>
      <Field label={S.fields.kind} required>
        <Select
          disabled={idLocked}
          value={form.kind}
          onChange={(_e, d) => setForm({ ...form, kind: d.value as ConnectorKind })}
        >
          {CONNECTOR_KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </Select>
      </Field>
      <fieldset>
        <legend>{S.fields.domains}</legend>
        {readable.map((d) => (
          <Checkbox
            key={d.domain_id}
            label={d.display_name}
            checked={form.domainIds.includes(d.domain_id)}
            onChange={(_e, data) =>
              setForm({
                ...form,
                domainIds:
                  data.checked === true
                    ? [...form.domainIds, d.domain_id]
                    : form.domainIds.filter((x) => x !== d.domain_id),
              })
            }
          />
        ))}
      </fieldset>
      <Field
        label={S.fields.settings}
        hint={
          form.kind === "azure_monitor_ai"
            ? `${S.settingsHint} ${S.azureMonitorHint}`
            : S.settingsHint
        }
        validationState={settings === undefined ? "error" : "none"}
        validationMessage={settings === undefined ? S.settingsInvalid : undefined}
      >
        <Textarea
          value={form.settingsText}
          onChange={(_e, d) => setForm({ ...form, settingsText: d.value })}
        />
      </Field>
      <CredentialReferenceField
        value={form.credential}
        kinds={offeredKinds(query.data?.data.credential_kinds)}
        onChange={(credential) => setForm({ ...form, credential })}
      />
      <Checkbox
        label={S.fields.enabled}
        checked={form.enabled}
        onChange={(_e, d) => setForm({ ...form, enabled: d.checked === true })}
      />
    </>
  );

  return (
    <>
      <div style={{ display: "flex", gap: 12, alignItems: "end" }}>
        <Button
          appearance="primary"
          onClick={() => {
            closeDialog();
            setDone(null);
            setForm(EMPTY_FORM);
            setDialog({ kind: "create" });
          }}
        >
          {S.create}
        </Button>
        <Field label="Filter by kind">
          <Select value={kindFilter} onChange={(_e, d) => setKindFilter(d.value)}>
            <option value="">All kinds</option>
            {CONNECTOR_KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <p data-testid="restart-note">{S.restartNote}</p>
      {done === null ? null : (
        <div role="status" data-testid="change-done">
          {done}
          {warnings.length === 0 ? null : (
            <ul data-testid="connector-warnings">
              {warnings.map((w) => (
                <li key={w}>{S.warningText(w)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {grantNote === null ? null : (
        <div role={grantNote.ok ? "status" : "alert"} data-testid="worker-access-result">
          {grantNote.text}
        </div>
      )}
      {read.isError ? (
        <div role="alert" data-testid="read-error">
          {S.dialog.readFailed} {changeErrorText(read.error)}
        </div>
      ) : null}
      <FirstSourcesPanel
        status={sourceStatus.data?.data}
        statusFailed={sourceStatus.isError}
        statusLoading={sourceStatus.isPending}
        onConnect={(kind) => {
          closeDialog();
          setDone(null);
          setForm({ ...EMPTY_FORM, kind, settingsText: SS.connectTemplate[kind] ?? "" });
          setDialog({ kind: "create" });
        }}
      />
      {items.length === 0 ? null : (
        <DataTable
          label={S.title}
          rows={items}
          getRowId={(row) => row.connector_id}
          getRowProps={() => ({ "data-testid": "connector-row" })}
          columns={[
            { key: "id", header: S.headers.id, render: (r) => <code>{r.connector_id}</code> },
            { key: "kind", header: S.headers.kind, render: (r) => r.connector_kind },
            {
              key: "domains",
              header: S.headers.domains,
              render: (r) => (
                <span style={{ display: "inline-flex", flexDirection: "column", rowGap: 4 }}>
                  {r.domain_ids.map((id) => (
                    <EntityName
                      key={id}
                      name={readable.find((d) => d.domain_id === id)?.display_name}
                      id={id}
                      kind="domain"
                    />
                  ))}
                </span>
              ),
            },
            {
              key: "credential",
              header: S.headers.credential,
              render: (r) => describeReference(r.credential),
            },
            {
              key: "status",
              header: S.headers.status,
              render: (r) => (
                <StatusPill
                  label={r.status}
                  tone={r.status === "retired" ? "neutral" : r.enabled ? "success" : "warning"}
                />
              ),
            },
            {
              key: "run-status",
              header: S.headers.runStatus,
              render: (r) => (
                <RunStatusCell
                  run={sourceStatus.data?.data.connectors.find((c) => c.kind === r.connector_kind)}
                  kind={r.connector_kind}
                  statusFailed={sourceStatus.isError}
                  statusLoading={sourceStatus.isPending}
                  workerAccess={{
                    domainNames: r.domain_ids.map(domainName).join(", "),
                    canGrant: holdsPolicyManage(r.domain_ids),
                    granting: grant.isPending,
                    onGrant: () => void grantWorker(r.connector_id, false),
                  }}
                />
              ),
            },
            {
              key: "warnings",
              header: S.headers.warnings,
              render: (r) => (r.warnings ?? []).join(", ") || "None",
            },
            {
              key: "actions",
              header: S.headers.actions,
              render: (r) => (
                <span style={{ display: "inline-flex", gap: 8 }}>
                  <Button
                    size="small"
                    aria-label={`${S.edit} ${r.connector_id}`}
                    disabled={r.status === "retired"}
                    onClick={() => {
                      setForm({
                        connectorId: r.connector_id,
                        kind: r.connector_kind,
                        domainIds: r.domain_ids,
                        settingsText: settingsToText(r.settings),
                        credential: fromReference(r.credential),
                        enabled: r.enabled,
                      });
                      openRead(r, (etag) => ({ kind: "replace", view: r, etag }));
                    }}
                  >
                    {S.edit}
                  </Button>
                  <Button
                    size="small"
                    aria-label={`${r.enabled ? S.disable : S.enable} ${r.connector_id}`}
                    disabled={r.status === "retired"}
                    onClick={() =>
                      openRead(r, (etag) => ({
                        kind: "action",
                        view: r,
                        action: r.enabled ? "disable" : "enable",
                        etag,
                      }))
                    }
                  >
                    {r.enabled ? S.disable : S.enable}
                  </Button>
                  <Button
                    size="small"
                    aria-label={`${S.retire} ${r.connector_id}`}
                    disabled={r.status === "retired"}
                    onClick={() =>
                      openRead(r, (etag) => ({ kind: "action", view: r, action: "retire", etag }))
                    }
                  >
                    {S.retire}
                  </Button>
                </span>
              ),
            },
          ]}
        />
      )}

      {dialog?.kind === "create" ? (
        <ChangeConfirmDialog
          open
          title={S.dialog.create}
          target={form.connectorId.trim() === "" ? "(new connector)" : form.connectorId.trim()}
          version={S.dialog.noVersion}
          diff={[
            {
              field: "connector",
              before: "none",
              after: `${form.kind}, ${form.domainIds.length} domain(s), credential ${form.credential.kind}`,
            },
          ]}
          reasonMode="code"
          controlsValid={formValid}
          reasonNote={S.restartNote}
          submitting={create.isPending}
          error={create.isError ? changeErrorText(create.error) : undefined}
          controls={controls(false)}
          onSubmit={() => {
            const b = body();
            if (b === undefined) return;
            void create.mutateAsync(b).then(
              (r) => finishAndGrant(S.dialog.create, r.data),
              () => undefined, // the dialog shows create.error
            );
          }}
          onClose={closeDialog}
        />
      ) : null}

      {dialog?.kind === "replace" ? (
        <ChangeConfirmDialog
          open
          title={S.dialog.replace}
          target={dialog.view.connector_id}
          version={dialog.etag ?? "unknown"}
          diff={[
            {
              field: "domains",
              before: dialog.view.domain_ids.join(", "),
              after: form.domainIds.join(", "),
            },
            {
              field: "credential",
              before: describeReference(dialog.view.credential),
              after: describeReference(toReference(form.credential)),
            },
          ]}
          reasonMode="code"
          controlsValid={formValid}
          reasonNote={S.restartNote}
          submitting={replace.isPending}
          error={replace.isError ? changeErrorText(replace.error) : undefined}
          controls={controls(true)}
          onSubmit={() => {
            const b = body();
            if (b === undefined) return;
            void replace.mutateAsync({ body: b, etag: dialog.etag }).then(
              (r) => finishAndGrant(S.dialog.replace, r.data),
              () => undefined, // the dialog shows replace.error
            );
          }}
          onClose={closeDialog}
        />
      ) : null}

      {dialog?.kind === "action" ? (
        <ChangeConfirmDialog
          open
          title={S.dialog[dialog.action]}
          target={dialog.view.connector_id}
          version={dialog.etag ?? "unknown"}
          diff={[
            {
              field: "status",
              before: dialog.view.status,
              after:
                dialog.action === "retire"
                  ? "retired"
                  : dialog.action === "enable"
                    ? "enabled"
                    : "disabled",
            },
          ]}
          reasonMode="code"
          submitting={act.isPending}
          error={act.isError ? changeErrorText(act.error) : undefined}
          onSubmit={() => {
            const what = S.dialog[dialog.action];
            void act
              .mutateAsync({
                connectorId: dialog.view.connector_id,
                action: dialog.action,
                etag: dialog.etag,
              })
              .then(
                (r) =>
                  dialog.action === "enable" ? finishAndGrant(what, r.data) : finish(what, r.data),
                () => undefined, // the dialog shows act.error
              );
          }}
          onClose={closeDialog}
        />
      ) : null}
    </>
  );
}

export function ConnectorsPage(): ReactElement {
  return (
    <PageTemplate title={S.title} summary={S.description} help={S.descriptionHelp}>
      <ConnectorsBody />
    </PageTemplate>
  );
}
