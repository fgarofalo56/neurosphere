import {
  Button,
  MessageBar,
  MessageBarBody,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableHeaderCell,
  TableRow,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactElement } from "react";
import { reasonOf } from "../registration/api";
import { StatusPill, Timestamp, type StatusTone } from "../../../design-system";
import { EntityRef, IdText } from "../explorerParts";
import { IDENTITY_KEY, useDeclareRunAs, useSubjectIdentities } from "./api";
import { RunAsField } from "./RunAsField";
import { IDENTITY_STRINGS } from "./strings";
import {
  EMPTY_RUN_AS,
  runAsBody,
  runAsIsEmpty,
  runAsProblems,
  type CollectionState,
  type IdentityView,
  type RunAsValue,
} from "./types";

const S = IDENTITY_STRINGS.panel;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", gap: tokens.spacingVerticalS },
  row: { display: "flex", gap: tokens.spacingHorizontalS, alignItems: "center", flexWrap: "wrap" },
  identity: {
    borderTop: `1px solid ${tokens.colorNeutralStroke2}`,
    paddingTop: tokens.spacingVerticalS,
  },
});

const TONES: Record<CollectionState, StatusTone> = {
  collected: "success",
  partial: "warning",
  not_collected: "neutral",
  failed: "danger",
};

/** The collection state in words; a partial or unknown state is never shown as an empty table. */
function CollectionBanner({ identity }: { readonly identity: IdentityView }): ReactElement {
  const state = identity.collection;
  return (
    <MessageBar
      intent={state === "collected" ? "success" : state === "failed" ? "error" : "warning"}
      data-testid="identity-collection"
    >
      <MessageBarBody>
        <StatusPill label={S.states[state] ?? state} tone={TONES[state]} />{" "}
        {S.stateText[state] ?? ""}
        {identity.collection_reason === null ? null : (
          <>
            {" "}
            <code data-testid="identity-collection-reason">
              {S.reason(identity.collection_reason)}
            </code>
          </>
        )}
      </MessageBarBody>
    </MessageBar>
  );
}

function Entitlements({ identity }: { readonly identity: IdentityView }): ReactElement {
  const c = S.columns;
  if (identity.entitlements.length === 0) {
    // Only a complete collection may say "none observed"; any other state already said unknown.
    return identity.collection === "collected" ? <p>{S.noEntitlements}</p> : <></>;
  }
  return (
    <Table size="small" aria-label={`${S.title}: ${identity.display_name}`}>
      <TableHeader>
        <TableRow>
          <TableHeaderCell>{c.target}</TableHeaderCell>
          <TableHeaderCell>{c.role}</TableHeaderCell>
          <TableHeaderCell>{c.plane}</TableHeaderCell>
          <TableHeaderCell>{c.access}</TableHeaderCell>
          <TableHeaderCell>{c.source}</TableHeaderCell>
          <TableHeaderCell>{c.lastObserved}</TableHeaderCell>
          <TableHeaderCell>{c.ended}</TableHeaderCell>
        </TableRow>
      </TableHeader>
      <TableBody>
        {identity.entitlements.map((e) => (
          <TableRow key={e.edge_id} data-testid="identity-entitlement">
            <TableCell>
              <EntityRef id={e.target_id} name={e.target_name} kind={e.target_type} />
            </TableCell>
            <TableCell>{e.role_or_permission}</TableCell>
            <TableCell>{e.plane}</TableCell>
            <TableCell>
              {e.access}
              {e.access_reason === "unmapped_role" ? ` (${S.unmapped})` : ""}
            </TableCell>
            <TableCell>{e.source}</TableCell>
            <TableCell>
              <Timestamp value={e.last_observed} />
            </TableCell>
            <TableCell>{e.valid_to === null ? "" : <Timestamp value={e.valid_to} />}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function IdentityBlock({ identity }: { readonly identity: IdentityView }): ReactElement {
  const styles = useStyles();
  return (
    <section className={styles.identity} data-testid="identity-item">
      <div className={styles.row}>
        <strong>{identity.display_name}</strong>
        <StatusPill label={S.discovery[identity.discovery] ?? identity.discovery} />
        <span>{identity.identity_kind}</span>
      </div>
      {identity.client_id === null ? null : (
        <div>
          {S.clientId}: <IdText id={identity.client_id} />
        </div>
      )}
      {identity.resource_id === null ? null : (
        <div>
          {S.resourceId}: <IdText id={identity.resource_id} />
        </div>
      )}
      <CollectionBanner identity={identity} />
      {identity.planes.length === 0 ? null : (
        <div>
          {S.planes}: {identity.planes.join(", ")}
        </div>
      )}
      {identity.collected_at === null ? null : (
        <div>
          {S.collectedAt}: <Timestamp value={identity.collected_at} />
        </div>
      )}
      {identity.unmatched_targets === null || identity.unmatched_targets === 0 ? null : (
        <p data-testid="identity-unmatched">{S.unmatched(identity.unmatched_targets)}</p>
      )}
      <Entitlements identity={identity} />
      {identity.entitlements_truncated ? <p>{S.truncated}</p> : null}
    </section>
  );
}

function DeclareForm(props: {
  readonly domain: string;
  readonly entityId: string;
  readonly onClose: () => void;
}): ReactElement {
  const styles = useStyles();
  const [value, setValue] = useState<RunAsValue>(EMPTY_RUN_AS);
  const [attempted, setAttempted] = useState(false);
  const declare = useDeclareRunAs();
  const queryClient = useQueryClient();
  const blocked = runAsIsEmpty(value) || Object.keys(runAsProblems(value)).length > 0;
  const submit = (): void => {
    setAttempted(true);
    if (blocked) return;
    void declare.mutateAsync({ domain: props.domain, body: runAsBody(props.entityId, value) }).then(
      () => {
        void queryClient.invalidateQueries({ queryKey: [IDENTITY_KEY] });
        props.onClose();
      },
      () => undefined,
    );
  };
  const error = declare.error;
  return (
    <div className={styles.stack} data-testid="identity-declare-form">
      <RunAsField value={value} onChange={setValue} showProblems={attempted} />
      {error === null ? null : (
        <MessageBar intent="error">
          <MessageBarBody>{S.declareFailed(reasonOf(error))}</MessageBarBody>
        </MessageBar>
      )}
      <div className={styles.row}>
        <Button
          appearance="primary"
          data-testid="identity-declare-submit"
          disabled={declare.isPending}
          onClick={submit}
        >
          {declare.isPending ? S.declaring : S.declareSubmit}
        </Button>
        <Button onClick={props.onClose}>{S.cancel}</Button>
      </div>
    </div>
  );
}

export interface IdentityPanelProps {
  readonly domain: string;
  readonly entityId: string;
  /** Offer "Declare run-as identity" (agent versions and services; any subject when true). */
  readonly canDeclare?: boolean;
}

/** Run-as identities of one subject, their entitlements and collection state. */
export function IdentityPanel({
  domain,
  entityId,
  canDeclare = false,
}: IdentityPanelProps): ReactElement {
  const styles = useStyles();
  const [declaring, setDeclaring] = useState(false);
  const query = useSubjectIdentities({ domain, entityId });
  return (
    <div className={styles.stack} data-testid="identity-panel">
      {query.isPending ? (
        <Spinner size="tiny" label={S.loading} />
      ) : query.isError ? (
        <p role="alert">{S.failed}</p>
      ) : query.data.identities.length === 0 ? (
        <p data-testid="identity-none">{S.none}</p>
      ) : (
        query.data.identities.map((identity) => (
          <IdentityBlock key={identity.identity_id} identity={identity} />
        ))
      )}
      {canDeclare ? (
        declaring ? (
          <DeclareForm domain={domain} entityId={entityId} onClose={() => setDeclaring(false)} />
        ) : (
          <div>
            <Button data-testid="identity-declare" onClick={() => setDeclaring(true)}>
              {S.declare}
            </Button>
          </div>
        )
      ) : null}
    </div>
  );
}
