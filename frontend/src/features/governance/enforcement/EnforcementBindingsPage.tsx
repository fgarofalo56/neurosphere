import {
  Button,
  Field,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  Select,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useMemo, useRef, useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain, type DomainEntry } from "../../../app/domain";
import type { ApiError } from "../../../api/index.js";
import {
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  Timestamp,
} from "../../../design-system";
import { ChangeConfirmDialog, type ChangeDiffRow } from "../../governed-change";
import { POINT_CAPABILITIES } from "../policy/capabilities";
import { actionIntentHref } from "../policy/paths";
import { PolicyLoadError } from "../policy/ViolationsPage";
import {
  useCheckBinding,
  useDraftApply,
  useDraftRemove,
  useEnforcementBindings,
  useRecordResult,
} from "./data";
import { STRINGS as S } from "./strings";
import { ToolBindingRows } from "./tools/ToolBindingRows";
import type {
  ActionView,
  BindingCheckView,
  EnforcementBindingView,
  PointCapabilityView,
  Rollout,
} from "./types";

const ACTION_PROPOSE = "action.propose";
const GOVPOLICY_MANAGE = "govpolicy.manage";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  meta: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalXXS,
    margin: 0,
  },
  def: { margin: 0, overflowWrap: "anywhere" },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  mono: { fontFamily: tokens.fontFamilyMonospace },
});

/** Usability only: an unknown domain leaves the control enabled and the API answers 403. */
function holds(domains: readonly DomainEntry[], domainId: string, permission: string): boolean {
  const entry = domains.find((d) => d.domain_id === domainId);
  return entry === undefined ? true : entry.permissions.includes(permission);
}

export function refusalText(error: ApiError): string {
  const reason = error.problem?.reason;
  if (reason !== undefined && S.reasons[reason] !== undefined) return S.reasons[reason];
  return error.problem?.detail ?? error.message;
}

function capabilityOf(view: EnforcementBindingView): PointCapabilityView {
  if (view.capability !== null) return view.capability;
  const fallback = POINT_CAPABILITIES.gateway;
  return { point: "gateway", ...fallback };
}

type Pending =
  { readonly kind: "apply"; readonly rollout: Rollout } | { readonly kind: "remove" } | null;

function BindingPanel({
  domainId,
  view,
  canPropose,
  canManage,
  onChanged,
}: {
  readonly domainId: string;
  readonly view: EnforcementBindingView;
  readonly canPropose: boolean;
  readonly canManage: boolean;
  readonly onChanged: () => void;
}): ReactElement {
  const styles = useStyles();
  const binding = view.binding;
  const bindingId = binding.binding_id;
  const capability = capabilityOf(view);
  const [gatewayId, setGatewayId] = useState<string>(
    view.gateway_id ?? view.gateways[0]?.gateway_id ?? "",
  );
  const [pending, setPending] = useState<Pending>(null);
  const [drafted, setDrafted] = useState<ActionView | null>(null);
  const [checked, setChecked] = useState<BindingCheckView | null>(null);
  const [recorded, setRecorded] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const apply = useDraftApply();
  const remove = useDraftRemove();
  const record = useRecordResult();
  const check = useCheckBinding();
  const busy = apply.isPending || remove.isPending || record.isPending || check.isPending;
  // One key per (binding version, verb): a retried click replays the same draft.
  const keys = useMemo(
    () => ({
      canary: `button-govgw-${crypto.randomUUID()}`,
      all: `button-govgw-${crypto.randomUUID()}`,
      remove: `button-govgw-${crypto.randomUUID()}`,
    }),
    [view.etag],
  );
  const enforce = binding.mode === "enforce";
  const advisory = view.advisory;
  const gatewayChoice = view.gateway_id ?? (gatewayId === "" ? null : gatewayId);
  const noGateway = gatewayChoice === null;
  const writeBlocked = !enforce || advisory !== null || noGateway || !canPropose || busy;

  const run = async <T,>(fn: () => Promise<T>): Promise<T | null> => {
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e as ApiError);
      return null;
    }
  };

  const diff: readonly ChangeDiffRow[] =
    pending === null
      ? []
      : pending.kind === "apply"
        ? [
            { field: S.rolloutField, before: S.absent, after: pending.rollout },
            { field: S.removeField, before: S.absent, after: S.present },
          ]
        : [{ field: S.removeField, before: S.present, after: S.removed }];

  const submit = async (): Promise<void> => {
    if (pending === null) return;
    const result = await run(() =>
      pending.kind === "apply"
        ? apply.mutateAsync({
            domainId,
            bindingId,
            rollout: pending.rollout,
            gatewayId: view.gateway_id === null ? gatewayChoice : null,
            idempotencyKey: keys[pending.rollout],
          })
        : remove.mutateAsync({
            domainId,
            bindingId,
            gatewayId: view.gateway_id === null ? gatewayChoice : null,
            idempotencyKey: keys.remove,
          }),
    );
    setPending(null);
    if (result !== null) {
      setDrafted(result);
      setRecorded(false);
    }
  };

  return (
    <Panel title={binding.policy_id} testId="enforcement-binding">
      <div className={styles.stack}>
        <dl className={styles.meta}>
          <dt>{S.mode}</dt>
          <dd className={styles.def} data-testid="binding-mode">
            <StatusPill
              label={S.modes[binding.mode ?? "audit"] ?? binding.mode ?? "audit"}
              tone={enforce ? "warning" : "info"}
            />
          </dd>
          <dt>{S.state}</dt>
          <dd className={styles.def} data-testid="binding-state">
            {binding.state}
          </dd>
          <dt>{S.lastVerified}</dt>
          <dd className={styles.def}>
            {binding.last_verified_at == null ? (
              S.never
            ) : (
              <Timestamp value={binding.last_verified_at} />
            )}
          </dd>
          <dt>{S.canBlock}</dt>
          <dd className={styles.def} data-testid="binding-capability">
            <StatusPill
              label={capability.can_block ? S.canBlockYes : S.canBlockNo}
              tone={capability.can_block ? "success" : "neutral"}
            />{" "}
            {capability.what_it_blocks}
          </dd>
          <dt>{S.gateway}</dt>
          <dd className={styles.def}>
            {view.gateway_id !== null ? (
              <span className={styles.mono} data-slot="entity-id">
                {view.gateway_id}
              </span>
            ) : view.gateways.length === 0 ? (
              S.gatewayNone
            ) : (
              <Field label={S.gatewayPick}>
                <Select
                  value={gatewayId}
                  data-testid="gateway-select"
                  onChange={(_e, d) => setGatewayId(d.value)}
                >
                  {view.gateways.map((g) => (
                    <option key={g.gateway_id} value={g.gateway_id}>
                      {`${g.name} (${g.mode})`}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
          </dd>
        </dl>
        {advisory !== null ? (
          <MessageBar intent="warning" data-testid="binding-advisory">
            <MessageBarBody>{advisory}</MessageBarBody>
          </MessageBar>
        ) : null}
        {!enforce ? <p data-testid="binding-not-enforce">{S.notEnforce}</p> : null}
        {enforce && advisory === null && noGateway ? (
          <p data-testid="binding-no-gateway">{S.noGateway}</p>
        ) : null}
        {!canPropose ? <p data-testid="no-propose">{S.noPropose}</p> : null}
        {!canManage ? <p data-testid="no-manage">{S.noManage}</p> : null}
        {view.note !== null ? (
          <p data-testid="binding-note" className={styles.def}>
            {view.note}
          </p>
        ) : null}
        <div className={styles.actions}>
          <Button
            appearance="primary"
            disabled={writeBlocked}
            data-testid="apply-canary"
            onClick={(e) => {
              opener.current = e.currentTarget;
              setPending({ kind: "apply", rollout: "canary" });
            }}
          >
            {S.applyCanary}
          </Button>
          <Button
            disabled={writeBlocked}
            data-testid="apply-all"
            onClick={(e) => {
              opener.current = e.currentTarget;
              setPending({ kind: "apply", rollout: "all" });
            }}
          >
            {S.applyAll}
          </Button>
          <Button
            disabled={advisory !== null || noGateway || !canPropose || busy}
            data-testid="remove"
            onClick={(e) => {
              opener.current = e.currentTarget;
              setPending({ kind: "remove" });
            }}
          >
            {S.remove}
          </Button>
          <Button
            disabled={!canManage || advisory !== null || busy}
            data-testid="check"
            onClick={() => {
              void run(() => check.mutateAsync({ domainId, bindingId })).then((r) => {
                if (r !== null) setChecked(r);
              });
            }}
          >
            {check.isPending ? S.working : S.check}
          </Button>
        </div>
        {error !== null ? (
          <MessageBar intent="error" role="alert" data-testid="binding-refusal">
            <MessageBarBody>
              <MessageBarTitle>{S.refused}</MessageBarTitle>
              {refusalText(error)}
              {error.problem?.reason !== undefined ? (
                <>
                  {" "}
                  (<code data-testid="binding-refusal-reason">{error.problem.reason}</code>)
                </>
              ) : null}
            </MessageBarBody>
          </MessageBar>
        ) : null}
        {drafted !== null ? (
          <MessageBar intent="success" role="status" data-testid="binding-drafted">
            <MessageBarBody>
              <MessageBarTitle>{recorded ? S.recorded : S.drafted}</MessageBarTitle>
              {recorded ? null : <>{S.draftedDetail} </>}
              <Link to={actionIntentHref(drafted.intent.intent_id)}>{S.openAction}</Link>{" "}
              {!recorded ? (
                <Button
                  size="small"
                  disabled={!canManage || busy}
                  data-testid="record"
                  onClick={() => {
                    void run(() =>
                      record.mutateAsync({
                        domainId,
                        bindingId,
                        intentId: drafted.intent.intent_id,
                      }),
                    ).then((r) => {
                      if (r !== null) {
                        setRecorded(true);
                        onChanged();
                      }
                    });
                  }}
                >
                  {S.record}
                </Button>
              ) : null}
            </MessageBarBody>
          </MessageBar>
        ) : null}
        {checked !== null ? (
          <MessageBar
            intent={checked.drifted ? "warning" : "success"}
            role="status"
            data-testid="binding-check"
            data-drifted={checked.drifted ? "true" : "false"}
          >
            <MessageBarBody>
              {checked.drifted ? S.checkDrifted : S.checkClean}
              {checked.reason !== null ? (
                <>
                  {" "}
                  (<code>{checked.reason}</code>)
                </>
              ) : null}
            </MessageBarBody>
          </MessageBar>
        ) : null}
      </div>
      <ChangeConfirmDialog
        open={pending !== null}
        title={pending?.kind === "remove" ? S.confirmRemove : S.confirmApply}
        target={`${bindingId} on ${gatewayChoice ?? S.gatewayNone}`}
        version={view.etag}
        diff={diff}
        submitting={apply.isPending || remove.isPending}
        triggerRef={opener}
        onClose={() => setPending(null)}
        onSubmit={() => void submit()}
      />
    </Panel>
  );
}

function BindingList({ domainId }: { readonly domainId: string }): ReactElement {
  const { domains } = useSelectedDomain();
  const query = useEnforcementBindings({ domainId });
  if (query.isError) return <PolicyLoadError error={query.error} />;
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="enforcement-loading">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  }
  const items = query.data.items.filter((v) => !v.retired);
  if (items.length === 0) {
    return (
      <div data-testid="empty-state">
        <EmptyStateWithNext title={S.empty} nextText={S.emptyNext} />
      </div>
    );
  }
  const canPropose = holds(domains, domainId, ACTION_PROPOSE);
  const canManage = holds(domains, domainId, GOVPOLICY_MANAGE);
  return (
    <section aria-label={S.heading} data-testid="enforcement-bindings">
      {items.map((view) => (
        <div key={view.binding.binding_id} data-binding-id={view.binding.binding_id}>
          <BindingPanel
            key={view.etag}
            domainId={domainId}
            view={view}
            canPropose={canPropose}
            canManage={canManage}
            onChanged={() => void query.refetch()}
          />
        </div>
      ))}
    </section>
  );
}

/** PRP-112 item 6: gateway bindings, what each point can block, and the governed apply flow. */
export function EnforcementBindingsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate title={S.title} summary={S.summary}>
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext title={S.domainRequired} nextText={S.domainNext} />
        </div>
      ) : (
        <>
          <BindingList domainId={domainId} />
          <ToolBindingRows domainId={domainId} />
        </>
      )}
    </PageTemplate>
  );
}
