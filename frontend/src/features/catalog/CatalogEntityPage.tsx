import {
  Button,
  Dropdown,
  Field,
  Input,
  Option,
  Tab,
  TabList,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useRef, useState, type ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { ForbiddenError, StaleVersionError, type ApiError } from "../../api/index.js";
import { useSelectedDomain } from "../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  Timestamp,
  humanizeId,
} from "../../design-system";
import { ChangeConfirmDialog, type ChangeDiffRow } from "../governed-change";
import {
  useDeprecate,
  useEntity,
  useImpact,
  useNeighbors,
  useRecertify,
  useReloadEntity,
} from "./explorerHooks";
import { AgentApprovalPanel } from "./approval/AgentApprovalPanel";
import { EntityFormPanel } from "./EntityForm";
import { HistoryTab } from "./history/HistoryTab";
import { HISTORY_STRINGS } from "./history/strings";
import { EntityTypeRows, relationLabel } from "./EntityTypeDetails";
import { isFormType } from "./entityFormModel";
import { REASON_CODES, type ReasonCode } from "./reasonCodes";
import {
  DomainRef,
  EdgeRef,
  EntityRef,
  LifecyclePill,
  QueryProblem,
  edgeHref,
  mapHref,
} from "./explorerParts";
import { EXPLORER_STRINGS } from "./explorerStrings";
import type { CatalogEntityView, GraphResultView } from "./explorerTypes";
import { CATALOG_EXPLORER_ROUTE } from "./paths";

const S = EXPLORER_STRINGS.entity;
const L = S.lineage;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  row: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-end",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalS,
  },
});

/** The catalog name of a node, if the result carries one. */
function catalogNameOf(result: GraphResultView, id: string): string | undefined {
  const name = result.nodes.find((n) => n.id === id)?.display_name;
  return name === null || name === undefined || name === "" ? undefined : name;
}

/** A readable name for a node: its catalog name, else one derived from its id. */
function nameOf(result: GraphResultView, id: string): string {
  return catalogNameOf(result, id) ?? humanizeId(id);
}

/** Heading text for an entity: its name, else a readable name derived from the id. */
function nameFor(entity: CatalogEntityView): string {
  const name = entity.display_name;
  return name === null || name === undefined || name.trim() === "" ? humanizeId(entity.id) : name;
}

const EXPLORER_NEXT = { label: "Browse the catalog", to: `/${CATALOG_EXPLORER_ROUTE}` } as const;

function Truncation({ result }: { readonly result: GraphResultView }): ReactElement | null {
  if (!result.truncated) return null;
  return <p data-testid="lineage-truncated">{L.truncated(result.truncated_reason)}</p>;
}

function NeighborsTable({
  entity,
  result,
}: {
  readonly entity: CatalogEntityView;
  readonly result: GraphResultView;
}): ReactElement {
  if (result.edges.length === 0) {
    return (
      <>
        <Truncation result={result} />
        <EmptyStateWithNext title={L.noNeighbors} next={EXPLORER_NEXT} testId="no-neighbors" />
      </>
    );
  }
  return (
    <>
      <Truncation result={result} />
      <DataTable
        label={L.neighborsTitle}
        rows={result.edges}
        getRowId={(e) => e.edge_id}
        getRowProps={(e) => ({ "data-testid": "neighbor-row", "data-edge": e.edge_id })}
        columns={[
          {
            key: "edge",
            header: L.table.edge,
            render: (e) => (
              <EdgeRef id={e.edge_id} label={humanizeId(relationLabel(e.relation_type))} />
            ),
          },
          {
            key: "relation",
            header: L.table.relation,
            render: (e) => relationLabel(e.relation_type),
          },
          {
            key: "direction",
            header: L.table.direction,
            render: (e) => (e.source_id === entity.id ? L.outgoing : L.incoming),
          },
          {
            key: "other",
            header: L.table.other,
            render: (e) => {
              const other = e.source_id === entity.id ? e.target_id : e.source_id;
              return <EntityRef id={other} name={catalogNameOf(result, other)} />;
            },
          },
          {
            key: "status",
            header: L.table.status,
            render: (e) => (
              <StatusPill label={e.status} tone={e.status === "curated" ? "info" : "neutral"} />
            ),
          },
          { key: "confidence", header: L.table.confidence, render: (e) => e.confidence.toFixed(2) },
          {
            key: "map",
            header: L.table.map,
            render: (e) => <Link to={mapHref(e.domain_id)}>{L.showOnMap}</Link>,
          },
        ]}
      />
    </>
  );
}

function ImpactTable({ result }: { readonly result: GraphResultView }): ReactElement {
  if (result.paths.length === 0) {
    return (
      <>
        <Truncation result={result} />
        <EmptyStateWithNext title={L.noImpact} next={EXPLORER_NEXT} testId="no-impact" />
      </>
    );
  }
  return (
    <>
      <Truncation result={result} />
      <DataTable
        label={L.impactTitle}
        rows={result.paths.map((p, i) => ({ ...p, key: `${String(i)}:${p.node_ids.join(">")}` }))}
        getRowId={(p) => p.key}
        getRowProps={() => ({ "data-testid": "impact-row" })}
        columns={[
          {
            key: "path",
            header: L.table.path,
            render: (p) => p.node_ids.map((id) => nameOf(result, id)).join(" > "),
          },
          { key: "hops", header: L.table.hops, render: (p) => String(p.edge_ids.length) },
          {
            key: "edges",
            header: L.table.edges,
            render: (p) =>
              p.edge_ids.map((id, index) => (
                <span key={id}>
                  <Link to={edgeHref(id)}>{L.edgeLink(index + 1)}</Link>{" "}
                </span>
              )),
          },
        ]}
      />
    </>
  );
}

function LineageSection({ entity }: { readonly entity: CatalogEntityView }): ReactElement {
  const [direction, setDirection] = useState<"downstream" | "upstream">("downstream");
  const neighbors = useNeighbors({ entityId: entity.id });
  const impact = useImpact({ entityId: entity.id, direction });
  return (
    <>
      <Panel
        title={L.neighborsTitle}
        actions={<Link to={mapHref(entity.domain_id)}>{L.showOnMap}</Link>}
      >
        {neighbors.isError ? (
          <QueryProblem
            error={neighbors.error}
            title={L.failed}
            onRetry={() => void neighbors.refetch()}
          />
        ) : neighbors.data === undefined ? (
          <LoadingState label={L.loading} rows={3} />
        ) : (
          <NeighborsTable entity={entity} result={neighbors.data} />
        )}
      </Panel>
      <Panel title={L.impactTitle}>
        <div>
          <Button
            appearance={direction === "downstream" ? "primary" : "secondary"}
            aria-pressed={direction === "downstream"}
            onClick={() => setDirection("downstream")}
          >
            {L.downstream}
          </Button>
          <Button
            appearance={direction === "upstream" ? "primary" : "secondary"}
            aria-pressed={direction === "upstream"}
            onClick={() => setDirection("upstream")}
          >
            {L.upstream}
          </Button>
        </div>
        {impact.isError ? (
          <QueryProblem
            error={impact.error}
            title={L.failed}
            onRetry={() => void impact.refetch()}
          />
        ) : impact.data === undefined ? (
          <LoadingState label={L.loading} rows={3} />
        ) : (
          <ImpactTable result={impact.data} />
        )}
      </Panel>
    </>
  );
}

function ownersOf(
  entity: CatalogEntityView,
  result: GraphResultView | undefined,
): readonly string[] {
  if (result === undefined) return [];
  return result.edges
    .filter((e) => e.relation_type === "owned_by" && e.source_id === entity.id)
    .map((e) => e.target_id);
}

function changeError(error: ApiError | null): string | null {
  if (error === null) return null;
  if (error instanceof StaleVersionError) return S.stale;
  if (error instanceof ForbiddenError) return S.forbidden;
  return S.changeFailed;
}

type Change = "deprecate" | "recertify" | null;

function ReasonCodePicker(props: {
  readonly value: ReasonCode | "";
  readonly onChange: (value: ReasonCode | "") => void;
}): ReactElement {
  return (
    <Field label={S.reasonCodeLabel} hint={S.reasonCodeHint}>
      <Dropdown
        data-testid="reason-code"
        value={props.value === "" ? S.reasonCodeNone : S.reasonCodes[props.value]}
        selectedOptions={[props.value]}
        onOptionSelect={(_e, d) => props.onChange((d.optionValue ?? "") as ReasonCode | "")}
      >
        <Option value="">{S.reasonCodeNone}</Option>
        {REASON_CODES.map((code) => (
          <Option key={code} value={code}>
            {S.reasonCodes[code]}
          </Option>
        ))}
      </Dropdown>
    </Field>
  );
}

function Actions({ entity }: { readonly entity: CatalogEntityView }): ReactElement {
  const styles = useStyles();
  const reload = useReloadEntity();
  const deprecate = useDeprecate();
  const recertify = useRecertify();
  const [open, setOpen] = useState<Change>(null);
  const [days, setDays] = useState("365");
  const [done, setDone] = useState("");
  const [reasonCode, setReasonCode] = useState<ReasonCode | "">("");
  const [editing, setEditing] = useState(false);
  const { domains } = useSelectedDomain();
  const canCurate =
    domains
      .find((d) => d.domain_id === entity.domain_id)
      ?.permissions.includes("catalog.curate") === true;
  const canEdit = canCurate && isFormType(entity.entity_type);
  const codeArg = reasonCode === "" ? {} : { reasonCode };
  const triggerRef = useRef<HTMLElement | null>(null);
  const daysNumber = Number(days);
  const daysOk = Number.isInteger(daysNumber) && daysNumber >= 1 && daysNumber <= 730;
  const canDeprecate = entity.lifecycle_status === "draft" || entity.lifecycle_status === "active";
  const isOwner = entity.entity_type === "owner";
  const mutation = open === "recertify" ? recertify : deprecate;

  const diff: ChangeDiffRow[] =
    open === "recertify"
      ? [
          {
            field: "recertify_by",
            before: entity.recertify_by ?? S.never,
            after: S.recertifyByAfter(daysNumber),
          },
        ]
      : [{ field: "lifecycle_status", before: entity.lifecycle_status, after: "deprecated" }];

  const close = (): void => {
    setOpen(null);
    deprecate.reset();
    recertify.reset();
  };

  const submit = (): void => {
    const onSuccess = (next: CatalogEntityView): void => {
      setDone(S.changeDone(open === "recertify" ? S.recertified : S.deprecated, next.etag));
      close();
      void reload();
    };
    const onError = (): void => {
      // 409 or any refusal: re-read so the dialog shows the version the server now holds.
      void reload();
    };
    if (open === "recertify") {
      recertify.mutate(
        { entityId: entity.id, etag: entity.etag, validForDays: daysNumber, ...codeArg },
        { onSuccess, onError },
      );
    } else if (open === "deprecate") {
      deprecate.mutate(
        { entityId: entity.id, etag: entity.etag, ...codeArg },
        { onSuccess, onError },
      );
    }
  };

  return (
    <div className={styles.stack}>
      <div className={styles.row}>
        {canEdit ? (
          <Button
            data-testid="entity-edit"
            onClick={(e) => {
              triggerRef.current = e.currentTarget;
              setDone("");
              setEditing(true);
            }}
          >
            {S.edit}
          </Button>
        ) : null}
        {canDeprecate ? (
          <Button
            data-testid="deprecate-open"
            onClick={(e) => {
              triggerRef.current = e.currentTarget;
              setDone("");
              setOpen("deprecate");
            }}
          >
            {S.deprecate}
          </Button>
        ) : null}
        {isOwner ? (
          <>
            <Field
              label={S.validForDays}
              hint={S.validForHint}
              validationState={daysOk ? "none" : "error"}
            >
              <Input
                type="number"
                value={days}
                min={1}
                max={730}
                onChange={(_e, d) => setDays(d.value)}
              />
            </Field>
            <Button
              data-testid="recertify-open"
              disabled={!daysOk}
              onClick={(e) => {
                triggerRef.current = e.currentTarget;
                setDone("");
                setOpen("recertify");
              }}
            >
              {S.recertify}
            </Button>
          </>
        ) : null}
      </div>
      {editing ? (
        <EntityFormPanel
          domain={entity.domain_id}
          entity={entity}
          triggerRef={triggerRef}
          onCancel={() => setEditing(false)}
          onSaved={(next) => {
            setEditing(false);
            setDone(EXPLORER_STRINGS.form.updated(next.etag));
          }}
        />
      ) : null}
      {done === "" ? null : (
        <p role="status" data-testid="change-done">
          {done}
        </p>
      )}
      <ChangeConfirmDialog
        open={open !== null}
        title={open === "recertify" ? S.recertifyTitle : S.deprecateTitle}
        target={entity.id}
        version={entity.etag}
        diff={diff}
        submitting={mutation.isPending}
        reasonMode="code"
        controls={<ReasonCodePicker value={reasonCode} onChange={setReasonCode} />}
        reasonNote={reasonCode === "" ? undefined : S.reasonCodeNote(S.reasonCodes[reasonCode])}
        error={changeError(mutation.error)}
        triggerRef={triggerRef}
        onSubmit={submit}
        onClose={close}
      />
    </div>
  );
}

function Detail({ entity }: { readonly entity: CatalogEntityView }): ReactElement {
  const neighbors = useNeighbors({ entityId: entity.id });
  const owners = ownersOf(entity, neighbors.data);
  const f = S.fields;
  return (
    <Panel compact title={nameFor(entity)}>
      <dl>
        <dt>{f.id}</dt>
        <dd data-testid="entity-id">
          <code data-slot="entity-id">{entity.id}</code>
        </dd>
        <dt>{f.type}</dt>
        <dd>{entity.entity_type}</dd>
        <dt>{f.domain}</dt>
        <dd>
          <DomainRef id={entity.domain_id} />
        </dd>
        <dt>{f.lifecycle}</dt>
        <dd data-testid="entity-lifecycle">
          <LifecyclePill value={entity.lifecycle_status} />
        </dd>
        <dt>{f.version}</dt>
        <dd data-testid="entity-version">{entity.version}</dd>
        <dt>{f.etag}</dt>
        <dd data-testid="entity-etag">
          <code>{entity.etag}</code>
        </dd>
        <dt>{f.updated}</dt>
        <dd>
          <Timestamp value={entity.updated_at} />
        </dd>
        <EntityTypeRows entity={entity} />
        {entity.entity_type === "owner" ? (
          <>
            <dt>{f.ownerKind}</dt>
            <dd>{entity.owner_kind ?? ""}</dd>
            <dt>{f.recertifiedAt}</dt>
            <dd>
              {entity.recertified_at === undefined || entity.recertified_at === null ? (
                S.never
              ) : (
                <Timestamp value={entity.recertified_at} />
              )}
            </dd>
            <dt>{f.recertifyBy}</dt>
            <dd data-testid="entity-recertify-by">
              {entity.recertify_by === undefined || entity.recertify_by === null ? (
                S.never
              ) : (
                <Timestamp value={entity.recertify_by} />
              )}
            </dd>
          </>
        ) : (
          <>
            <dt>{f.owners}</dt>
            <dd data-testid="entity-owners">
              {owners.length === 0
                ? S.noOwners
                : owners.map((id) => (
                    <span key={id}>
                      <EntityRef
                        id={id}
                        name={
                          neighbors.data === undefined
                            ? undefined
                            : catalogNameOf(neighbors.data, id)
                        }
                        kind="owner"
                      />{" "}
                    </span>
                  ))}
            </dd>
          </>
        )}
      </dl>
    </Panel>
  );
}

function EntityBody({ entityId }: { readonly entityId: string }): ReactElement {
  const styles = useStyles();
  const entity = useEntity({ entityId });
  const [tab, setTab] = useState<"details" | "history">("details");
  if (entity.isError) {
    if (entity.error.status === 404)
      return (
        <EmptyStateWithNext title={S.notFound} next={EXPLORER_NEXT} testId="entity-not-found" />
      );
    return (
      <QueryProblem error={entity.error} title={S.failed} onRetry={() => void entity.refetch()} />
    );
  }
  if (entity.data === undefined) {
    return (
      <div aria-busy="true" data-testid="loading-state">
        <LoadingState label={S.loading} rows={5} />
      </div>
    );
  }
  return (
    <div className={styles.stack}>
      <TabList
        selectedValue={tab}
        onTabSelect={(_e, d) => setTab(d.value === "history" ? "history" : "details")}
        aria-label={HISTORY_STRINGS.tabsLabel}
      >
        <Tab value="details">{HISTORY_STRINGS.tabDetails}</Tab>
        <Tab value="history" data-testid="entity-tab-history">
          {HISTORY_STRINGS.tabHistory}
        </Tab>
      </TabList>
      {tab === "history" ? (
        <HistoryTab entity={entity.data} />
      ) : (
        <>
          <Detail entity={entity.data} />
          <Actions entity={entity.data} />
          {entity.data.entity_type === "agent_version" ? (
            <AgentApprovalPanel entity={entity.data} />
          ) : null}
          <LineageSection entity={entity.data} />
        </>
      )}
    </div>
  );
}

export function CatalogEntityPage(): ReactElement {
  const [params] = useSearchParams();
  const entityId = params.get("entity_id") ?? "";
  return (
    <PageTemplate
      title={S.title}
      summary={S.description}
      actions={<Link to={`/${CATALOG_EXPLORER_ROUTE}`}>{S.back}</Link>}
    >
      {entityId === "" ? (
        <EmptyStateWithNext title={S.idRequired} next={EXPLORER_NEXT} testId="entity-required" />
      ) : (
        <EntityBody key={entityId} entityId={entityId} />
      )}
    </PageTemplate>
  );
}
