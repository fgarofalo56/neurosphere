import type { ReactElement } from "react";
import { ForbiddenError, type ApiError } from "../../../api/index.js";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  humanizeId,
  type StatusTone,
} from "../../../design-system";
import { ADMIN_HOME_PATH } from "../shared/adminPaths";
import { QueryErrorState } from "../shared/AdminStates";
import { ADMIN_FEATURES_ROUTE } from "../sources/apiPaths";
import {
  asList,
  useChecklist,
  useSettings,
  useSystemStatus,
  type ChecklistStatus,
  type ComponentState,
} from "../shared/systemHooks";
import { SYSTEM_STRINGS as S } from "./strings";

const COMPONENT_TONE: Record<ComponentState, StatusTone> = {
  ok: "success",
  failed: "danger",
  disabled: "neutral",
  not_built: "neutral",
};

const CHECKLIST_TONE: Record<ChecklistStatus, StatusTone> = {
  complete: "success",
  missing: "warning",
  error: "danger",
  disabled: "neutral",
  not_applicable: "neutral",
};

function Loading({ label }: { readonly label: string }): ReactElement {
  return (
    <div aria-busy="true" data-testid="loading-state">
      <LoadingState label={label} rows={3} />
    </div>
  );
}

/**
 * A technical name in product words first; the technical name is secondary text beside it. The
 * words come from the product vocabulary when known, else are derived from the name.
 */
function NamedByProduct({
  name,
  words,
}: {
  readonly name: string;
  readonly words?: string | undefined;
}): ReactElement {
  return (
    <span data-testid="technical-name">
      <span>{words ?? humanizeId(name)}</span> <code data-slot="technical-name">{name}</code>
    </span>
  );
}

/** Failed components first, then the ones that work, then the ones that are off. */
const STATE_RANK: Record<ComponentState, number> = { failed: 0, ok: 1, disabled: 2, not_built: 3 };

/** An unexpected state (a newer API) sorts after every known one instead of producing NaN. */
function stateRank(state: string): number {
  return Object.prototype.hasOwnProperty.call(STATE_RANK, state)
    ? STATE_RANK[state as ComponentState]
    : Object.keys(STATE_RANK).length;
}

/** Reasons are codes from the API (never a host or a secret); they render as the code. */
function Reason({ value }: { readonly value: string | null }): ReactElement {
  return value === null ? <span>{S.noReason}</span> : <code>{value}</code>;
}

/**
 * A secondary panel that is denied shows one line, so the page has a single forbidden state (the
 * components panel owns it). Any other failure is still a retryable error, never an empty list.
 */
function SecondaryError({
  error,
  onRetry,
}: {
  readonly error: ApiError;
  readonly onRetry: () => void;
}): ReactElement {
  if (error instanceof ForbiddenError) return <p data-testid="panel-denied">{S.panelDenied}</p>;
  return <QueryErrorState error={error} onRetry={onRetry} />;
}

function ComponentsPanel(): ReactElement {
  const query = useSystemStatus({});
  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading label={S.loadingStatus} />;
  const components = [...asList(query.data.components)].sort(
    (a, b) => stateRank(a.state) - stateRank(b.state),
  );
  const working = components.filter((c) => c.state === "ok").length;
  const attention = components.filter((c) => c.state === "failed").length;
  return (
    <>
      <p data-testid="ready-state">{query.data.ready ? S.ready : S.notReady}</p>
      {components.length === 0 ? null : (
        <p data-testid="system-summary">{S.summary(working, components.length, attention)}</p>
      )}
      <p data-testid="stored-settings-state">
        {S.storedSettings(query.data.stored_settings?.status ?? S.notReported)}
      </p>
      {components.length === 0 ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext
            title={S.noComponents}
            next={{ label: S.noComponentsNext, to: ADMIN_HOME_PATH }}
          />
        </div>
      ) : (
        <DataTable
          label={S.componentsTitle}
          rows={components}
          getRowId={(row) => row.name}
          getRowProps={() => ({ "data-testid": "component-row" })}
          columns={[
            {
              key: "name",
              header: S.headers.component,
              render: (row) => (
                <NamedByProduct name={row.name} words={S.componentWords[row.name]} />
              ),
            },
            {
              key: "state",
              header: S.headers.state,
              render: (row) => (
                <StatusPill label={S.componentState[row.state]} tone={COMPONENT_TONE[row.state]} />
              ),
            },
            {
              key: "required",
              header: S.headers.required,
              render: (row) => (row.required ? S.yes : S.no),
            },
            {
              key: "reason",
              header: S.headers.reason,
              render: (row) => <Reason value={row.reason} />,
            },
          ]}
        />
      )}
    </>
  );
}

function ChecklistPanel(): ReactElement {
  const query = useChecklist({});
  if (query.isError) {
    return <SecondaryError error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading label={S.loadingChecklist} />;
  const items = asList(query.data.items);
  if (items.length === 0) {
    return (
      <div data-testid="empty-state">
        <EmptyStateWithNext
          title={S.noChecklist}
          next={{ label: S.noChecklistNext, to: ADMIN_HOME_PATH }}
        />
      </div>
    );
  }
  return (
    <DataTable
      label={S.checklistTitle}
      rows={items}
      getRowId={(row) => row.item_id}
      getRowProps={() => ({ "data-testid": "checklist-row" })}
      columns={[
        {
          key: "item",
          header: S.headers.item,
          render: (row) => <NamedByProduct name={row.item_id} />,
        },
        {
          key: "component",
          header: S.headers.component,
          render: (row) => (
            <NamedByProduct name={row.component} words={S.componentWords[row.component]} />
          ),
        },
        {
          key: "status",
          header: S.headers.status,
          render: (row) => (
            <StatusPill label={S.checklistStatus[row.status]} tone={CHECKLIST_TONE[row.status]} />
          ),
        },
        { key: "reason", header: S.headers.reason, render: (row) => <Reason value={row.reason} /> },
        {
          key: "docs",
          header: S.headers.docs,
          render: (row) => (row.doc_path === null ? S.noReason : <code>{row.doc_path}</code>),
        },
      ]}
    />
  );
}

function SettingsPanel(): ReactElement {
  const query = useSettings({});
  if (query.isError) {
    return <SecondaryError error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading label={S.loadingSettings} />;
  const items = asList(query.data.items);
  if (items.length === 0) {
    return (
      <div data-testid="empty-state">
        <EmptyStateWithNext
          title={S.noSettings}
          next={{ label: S.noSettingsNext, to: `/${ADMIN_FEATURES_ROUTE}` }}
        />
      </div>
    );
  }
  return (
    <DataTable
      label={S.settingsTitle}
      rows={items}
      getRowId={(row) => row.key}
      getRowProps={() => ({ "data-testid": "setting-row" })}
      columns={[
        { key: "key", header: S.headers.key, render: (row) => <NamedByProduct name={row.key} /> },
        { key: "source", header: S.headers.source, render: (row) => S.source[row.source] },
        {
          key: "restart",
          header: S.headers.restart,
          render: (row) =>
            row.restart_required ? <StatusPill label={S.restartRequired} tone="warning" /> : S.no,
        },
      ]}
    />
  );
}

/**
 * System status (PRP-45). Only the fields named in `systemHooks` are read: a configuration value,
 * host or secret that a response carries is never rendered. Editing stored settings is PRP-57.
 */
export function SystemPage(): ReactElement {
  return (
    <PageTemplate title={S.title} summary={S.description} help={S.descriptionHelp} layout="stack">
      <Panel title={S.componentsTitle}>
        <ComponentsPanel />
      </Panel>
      <Panel title={S.checklistTitle}>
        <ChecklistPanel />
      </Panel>
      <Panel title={S.settingsTitle}>
        <p>{S.settingsNote}</p>
        <SettingsPanel />
      </Panel>
    </PageTemplate>
  );
}
