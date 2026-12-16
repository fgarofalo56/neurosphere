import { Button, makeStyles, tokens } from "@fluentui/react-components";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type ReactElement } from "react";
import {
  DataTable,
  LoadingState,
  PageTemplate,
  Panel,
  Timestamp,
  humanizeId,
} from "../../../design-system";
import { NoDataEmptyState } from "../../source-status";
import { EntityFormPanel } from "../EntityForm";
import { useEntity } from "../explorerHooks";
import { DomainRef, EntityRef, QueryProblem } from "../explorerParts";
import { useUndeclaredAgents } from "./hooks";
import { UNDECLARED_STRINGS as S } from "./strings";
import type { UndeclaredAgentView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
});

function Seen({ value }: { readonly value: string | null }): ReactElement {
  return value === null ? <span>{S.never}</span> : <Timestamp value={value} />;
}

/** Loads the draft through the entity route and opens the existing form in edit mode for it. */
function RegisterPanel(props: {
  readonly agent: UndeclaredAgentView;
  readonly onClose: () => void;
  readonly onSaved: () => void;
  readonly triggerRef: React.RefObject<HTMLElement | null>;
}): ReactElement {
  const entity = useEntity({ entityId: props.agent.entity_id });
  if (entity.isError) {
    return (
      <QueryProblem
        error={entity.error}
        title={S.entityFailed}
        onRetry={() => void entity.refetch()}
      />
    );
  }
  if (entity.data === undefined) {
    return (
      <div aria-busy="true" data-testid="register-loading">
        <LoadingState label={S.entityLoading} rows={3} />
      </div>
    );
  }
  return (
    <div data-testid="register-panel">
      <EntityFormPanel
        domain={entity.data.domain_id}
        entity={entity.data}
        triggerRef={props.triggerRef}
        onCancel={props.onClose}
        onSaved={props.onSaved}
      />
    </div>
  );
}

function Rows(props: {
  readonly rows: readonly UndeclaredAgentView[];
  readonly onRegister: (agent: UndeclaredAgentView, trigger: HTMLElement) => void;
}): ReactElement {
  return (
    <DataTable
      label={S.title}
      rows={props.rows}
      getRowId={(a) => a.entity_id}
      getRowProps={(a) => ({ "data-testid": "undeclared-row", "data-agent": a.entity_id })}
      columns={[
        {
          key: "name",
          header: S.columns.name,
          render: (a) => <EntityRef id={a.entity_id} name={a.display_name} kind="agent" />,
        },
        { key: "domain", header: S.columns.domain, render: (a) => <DomainRef id={a.domain_id} /> },
        {
          key: "rule",
          header: S.columns.rule,
          render: (a) => a.discovery_rule ?? S.noRule,
        },
        { key: "first", header: S.columns.first, render: (a) => <Seen value={a.first_seen} /> },
        { key: "last", header: S.columns.last, render: (a) => <Seen value={a.last_seen} /> },
        {
          key: "action",
          header: S.columns.action,
          render: (a) => (
            <Button
              data-testid="undeclared-register"
              aria-label={S.registerLabel(
                a.display_name === "" ? humanizeId(a.entity_id) : a.display_name,
              )}
              onClick={(e) => props.onRegister(a, e.currentTarget)}
            >
              {S.register}
            </Button>
          ),
        },
      ]}
    />
  );
}

export function UndeclaredAgentsPage(): ReactElement {
  const styles = useStyles();
  const list = useUndeclaredAgents({});
  const queryClient = useQueryClient();
  const [registering, setRegistering] = useState<UndeclaredAgentView | null>(null);
  const [done, setDone] = useState(false);
  const triggerRef = useRef<HTMLElement | null>(null);

  const refresh = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["catalog-undeclared-agents"] });
    void queryClient.invalidateQueries({ queryKey: ["catalog-completeness"] });
  };

  let body: ReactElement;
  if (list.isError) {
    body = <QueryProblem error={list.error} title={S.failed} onRetry={() => void list.refetch()} />;
  } else if (list.data === undefined) {
    body = (
      <div aria-busy="true" data-testid="loading-state">
        <LoadingState label={S.loading} rows={5} />
      </div>
    );
  } else {
    const data = list.data;
    body = (
      <>
        {data.truncated ? (
          <p role="status" data-testid="undeclared-truncated">
            {S.truncated(data.max_scan_pages)}
          </p>
        ) : null}
        {data.items.length === 0 ? (
          <NoDataEmptyState what={S.empty} sources={["foundry"]} testId="empty-state" />
        ) : (
          <>
            <p data-testid="undeclared-count">{S.count(data.items.length)}</p>
            <Rows
              rows={data.items}
              onRegister={(agent, trigger) => {
                triggerRef.current = trigger;
                setDone(false);
                setRegistering(agent);
              }}
            />
          </>
        )}
      </>
    );
  }

  return (
    <PageTemplate title={S.title} summary={S.summary} help={S.description}>
      <div className={styles.stack} data-testid="undeclared-page">
        <Panel compact>
          <p data-testid="undeclared-note">{S.note}</p>
        </Panel>
        {registering === null ? null : (
          <RegisterPanel
            key={registering.entity_id}
            agent={registering}
            triggerRef={triggerRef}
            onClose={() => setRegistering(null)}
            onSaved={() => {
              setRegistering(null);
              setDone(true);
              refresh();
            }}
          />
        )}
        {done ? (
          <p role="status" data-testid="undeclared-saved">
            {S.registered}
          </p>
        ) : null}
        {body}
      </div>
    </PageTemplate>
  );
}
