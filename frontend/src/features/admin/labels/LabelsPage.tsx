import { Button, Checkbox, Field, Input, Select } from "@fluentui/react-components";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactElement } from "react";
import { useSelectedDomain } from "../../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  type StatusTone,
} from "../../../design-system";
import { ConfirmedChange, diffRows, type PendingChange } from "../notifications/ConfirmedChange";
import { QueryErrorState } from "../shared/AdminStates";
import { ADMIN_NEXT } from "../shared/nextSteps";
import { LABEL_MAPPINGS_KEY, LABEL_STATUS_KEY, LABEL_UNMAPPED_KEY } from "./hooks";
import { useLabelMappings, useLabelStatus, useUnmappedLabels } from "./hooks";
import { LabelSourceBanner } from "./LabelSourceBanner";
import { LineagePushPanel } from "./LineagePushPanel";
import { labelPaths } from "./paths";
import {
  LABELS_STRINGS as S,
  LIMITATION_TEXT,
  STATE_LABEL,
  reasonText,
  systemName,
} from "./strings";
import {
  CLASSIFICATIONS,
  LABEL_SYSTEMS,
  SENSITIVITY_CATEGORIES,
  type Classification,
  type LabelKind,
  type LabelState,
  type LabelSystem,
  type MappingEntry,
  type MappingView,
  type SensitivityCategory,
  type SystemStatus,
  type UnmappedLabel,
} from "./types";

const TONE: Readonly<Record<LabelState, StatusTone>> = {
  connected: "success",
  partial: "warning",
  not_connected: "neutral",
};
const KINDS: readonly LabelKind[] = ["sensitivity_label", "classification", "tag"];

interface DraftEntry {
  readonly key: number;
  readonly label_kind: LabelKind;
  readonly label_id: string;
  readonly categories: readonly SensitivityCategory[];
  readonly classification: Classification | "";
}

function Loading(): ReactElement {
  return (
    <div aria-busy="true" data-testid="loading-state">
      <LoadingState label={S.loading} rows={3} />
    </div>
  );
}

function slug(domain: string): string {
  const last = domain.split(":").pop() ?? "domain";
  return (
    last
      .toLowerCase()
      .replace(/[^a-z0-9._-]/g, "-")
      .slice(0, 40) || "domain"
  );
}

/** One mapping id per source and domain, within the API's id alphabet. */
export function mappingIdFor(system: LabelSystem, domain: string): string {
  return `${system.replace(/_/g, "-")}.${slug(domain)}`.slice(0, 64);
}

function StatusTable({ rows }: { readonly rows: readonly SystemStatus[] }): ReactElement {
  const H = S.headers;
  return (
    <DataTable
      label={S.statusTableLabel}
      rows={[...rows]}
      getRowId={(row) => row.system}
      getRowProps={() => ({ "data-testid": "label-status-row" })}
      columns={[
        { key: "system", header: H.system, render: (row) => systemName(row.system) },
        {
          key: "state",
          header: H.state,
          render: (row) => <StatusPill label={STATE_LABEL[row.state]} tone={TONE[row.state]} />,
        },
        {
          key: "assets",
          header: H.assets,
          render: (row) => `${row.assets_matched} of ${row.assets_in_scope}`,
        },
        {
          key: "read",
          header: H.read,
          render: (row) => (row.last_success === null ? "Never" : row.last_success),
        },
        {
          key: "notes",
          header: H.notes,
          render: (row) => (
            <>
              {reasonText(row.reason)}
              {row.limitations.map((key) => (
                <span key={key}> {LIMITATION_TEXT[key] ?? key}</span>
              ))}
              {row.end_of_support === null ? null : (
                <span> End of support: {row.end_of_support}.</span>
              )}
            </>
          ),
        },
      ]}
    />
  );
}

function toDrafts(entries: readonly MappingEntry[]): DraftEntry[] {
  return entries.map((e, key) => ({
    key,
    label_kind: e.label_kind,
    label_id: e.label_id,
    categories: e.sensitivity_categories,
    classification: e.classification ?? "",
  }));
}

function bodyEntries(drafts: readonly DraftEntry[]): MappingEntry[] {
  return drafts.map((d) => ({
    label_kind: d.label_kind,
    label_id: d.label_id.trim(),
    sensitivity_categories: d.categories,
    classification: d.classification === "" ? null : d.classification,
  }));
}

function EntryRow({
  draft,
  onChange,
  onRemove,
}: {
  readonly draft: DraftEntry;
  readonly onChange: (next: DraftEntry) => void;
  readonly onRemove: () => void;
}): ReactElement {
  return (
    <fieldset data-testid="label-entry" aria-label={`Label ${draft.label_id || "new"}`}>
      <Field label={S.labelKind}>
        <Select
          value={draft.label_kind}
          onChange={(_e, d) => onChange({ ...draft, label_kind: d.value as LabelKind })}
        >
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </Select>
      </Field>
      <Field label={S.labelId}>
        <Input
          value={draft.label_id}
          onChange={(_e, d) => onChange({ ...draft, label_id: d.value })}
        />
      </Field>
      <div role="group" aria-label={S.categories}>
        {SENSITIVITY_CATEGORIES.map((c) => (
          <Checkbox
            key={c}
            label={c}
            checked={draft.categories.includes(c)}
            onChange={(_e, d) =>
              onChange({
                ...draft,
                categories:
                  d.checked === true
                    ? [...draft.categories, c]
                    : draft.categories.filter((x) => x !== c),
              })
            }
          />
        ))}
      </div>
      <Field label={S.classification}>
        <Select
          value={draft.classification}
          onChange={(_e, d) =>
            onChange({ ...draft, classification: d.value as Classification | "" })
          }
        >
          <option value="">{S.classificationNone}</option>
          {CLASSIFICATIONS.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </Select>
      </Field>
      <Button
        size="small"
        onClick={onRemove}
        aria-label={`${S.removeEntry} ${draft.label_id || "row"}`}
      >
        {S.removeEntry}
      </Button>
    </fieldset>
  );
}

function MappingEditor({
  domain,
  system,
  mapping,
  seed,
  onSeedUsed,
}: {
  readonly domain: string;
  readonly system: LabelSystem;
  readonly mapping: MappingView | undefined;
  readonly seed: UnmappedLabel | null;
  readonly onSeedUsed: () => void;
}): ReactElement {
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState<DraftEntry[]>(() => toDrafts(mapping?.entries ?? []));
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState<PendingChange | null>(null);
  const [counter, setCounter] = useState(1000);

  // A new server version (reload, or a save elsewhere) resets the draft to what is stored.
  const version = mapping?.etag ?? "";
  useEffect(() => {
    setDrafts(toDrafts(mapping?.entries ?? []));
    setProblem(null);
  }, [version, system]);

  useEffect(() => {
    if (seed === null || seed.system !== system) return;
    setDrafts((current) => [
      ...current,
      {
        key: counter,
        label_kind: seed.label_kind,
        label_id: seed.label_id,
        categories: [],
        classification: "",
      },
    ]);
    setCounter((n) => n + 1);
    onSeedUsed();
  }, [seed]);

  const mappingId = mapping?.mapping_id ?? mappingIdFor(system, domain);

  const review = (): void => {
    if (drafts.some((d) => d.label_id.trim() === "")) return setProblem(S.needLabel);
    if (drafts.some((d) => d.categories.length === 0)) return setProblem(S.needCategory);
    setProblem(null);
    setSaved(false);
    const entries = bodyEntries(drafts);
    const body = { system, entries };
    const before =
      mapping === undefined
        ? null
        : ({ entries: JSON.stringify(mapping.entries) } as Record<string, unknown>);
    setPending({
      title: mapping === undefined ? "Create label mapping" : "Replace label mapping",
      target: mappingId,
      version: mapping?.etag ?? "new mapping",
      diff: diffRows(before, { entries: JSON.stringify(entries) }),
      request: {
        method: "PUT",
        path: labelPaths.mapping(domain, mappingId),
        body,
        ...(mapping === undefined ? {} : { ifMatch: mapping.etag }),
      },
    });
  };

  const refresh = (): void => {
    for (const key of [LABEL_MAPPINGS_KEY, LABEL_STATUS_KEY, LABEL_UNMAPPED_KEY]) {
      void queryClient.invalidateQueries({ queryKey: [key] });
    }
  };

  return (
    <div data-testid="label-mapping-editor">
      {drafts.length === 0 ? <p data-testid="label-mapping-empty">{S.noEntries}</p> : null}
      {drafts.map((d) => (
        <EntryRow
          key={d.key}
          draft={d}
          onChange={(next) => setDrafts(drafts.map((x) => (x.key === d.key ? next : x)))}
          onRemove={() => setDrafts(drafts.filter((x) => x.key !== d.key))}
        />
      ))}
      <Button
        onClick={() => {
          setDrafts([
            ...drafts,
            {
              key: counter,
              label_kind: "tag",
              label_id: "",
              categories: [],
              classification: "",
            },
          ]);
          setCounter(counter + 1);
        }}
      >
        {S.addEntry}
      </Button>
      <Button appearance="primary" onClick={review}>
        {S.review}
      </Button>
      {problem === null ? null : (
        <p role="alert" data-testid="label-mapping-problem">
          {problem}
        </p>
      )}
      {saved ? (
        <p role="status" data-testid="label-mapping-saved">
          {S.saved}
        </p>
      ) : null}
      {pending === null ? null : (
        <ConfirmedChange
          change={pending}
          onClose={() => setPending(null)}
          onDone={() => {
            setPending(null);
            setSaved(true);
            refresh();
          }}
        />
      )}
    </div>
  );
}

function MappingPanel({
  domain,
  seed,
  onSeedUsed,
}: {
  readonly domain: string;
  readonly seed: UnmappedLabel | null;
  readonly onSeedUsed: () => void;
}): ReactElement {
  const [system, setSystem] = useState<LabelSystem>("purview");
  const query = useLabelMappings(domain);
  useEffect(() => {
    if (seed !== null && (LABEL_SYSTEMS as readonly string[]).includes(seed.system)) {
      setSystem(seed.system as LabelSystem);
    }
  }, [seed]);
  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading />;
  const mapping = query.data.data.items.find((m) => m.system === system);
  return (
    <>
      <Field label={S.system}>
        <Select value={system} onChange={(_e, d) => setSystem(d.value as LabelSystem)}>
          {LABEL_SYSTEMS.map((s) => (
            <option key={s} value={s}>
              {systemName(s)}
            </option>
          ))}
        </Select>
      </Field>
      {mapping === undefined ? <p data-testid="label-no-mapping">{S.noMapping}</p> : null}
      <MappingEditor
        domain={domain}
        system={system}
        mapping={mapping}
        seed={seed}
        onSeedUsed={onSeedUsed}
      />
    </>
  );
}

function UnmappedPanel({
  domain,
  onAdd,
}: {
  readonly domain: string;
  readonly onAdd: (label: UnmappedLabel) => void;
}): ReactElement {
  const query = useUnmappedLabels(domain);
  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading />;
  const { items, truncated } = query.data.data;
  return (
    <>
      <p>{S.unmappedHint}</p>
      {truncated ? <p data-testid="label-unmapped-truncated">{S.truncated}</p> : null}
      {items.length === 0 ? (
        <p data-testid="label-unmapped-none">{S.unmappedNone}</p>
      ) : (
        <DataTable
          label={S.unmappedTableLabel}
          rows={[...items]}
          getRowId={(row) => `${row.system}|${row.label_kind}|${row.label_id}`}
          getRowProps={() => ({ "data-testid": "label-unmapped-row" })}
          columns={[
            { key: "system", header: "Source", render: (row) => systemName(row.system) },
            { key: "kind", header: "Kind", render: (row) => row.label_kind },
            { key: "label", header: "Label", render: (row) => row.label_name },
            { key: "assets", header: "Assets", render: (row) => row.assets },
            {
              key: "add",
              header: "Action",
              render: (row) => (
                <Button
                  size="small"
                  aria-label={`${S.addFromUnmapped} ${row.label_name}`}
                  onClick={() => onAdd(row)}
                >
                  {S.addFromUnmapped}
                </Button>
              ),
            },
          ]}
        />
      )}
    </>
  );
}

function StatusPanel({ domain }: { readonly domain: string }): ReactElement {
  const query = useLabelStatus(domain);
  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading />;
  const status = query.data.data;
  return (
    <>
      <LabelSourceBanner coverage={status} />
      {status.truncated ? <p data-testid="label-status-truncated">{S.truncated}</p> : null}
      <StatusTable rows={status.systems} />
    </>
  );
}

/** The "Customer labels" admin page (PRP-120 item 6). The API decides every request. */
export function LabelsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const [seed, setSeed] = useState<UnmappedLabel | null>(null);
  return (
    <PageTemplate title={S.title} description={S.description}>
      {domainId === "" ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext title={S.noDomain} next={ADMIN_NEXT.domains} />
        </div>
      ) : (
        <>
          <Panel title={S.statusTitle} landmark="region">
            <StatusPanel domain={domainId} />
          </Panel>
          <Panel title={S.mappingTitle} landmark="region">
            <MappingPanel domain={domainId} seed={seed} onSeedUsed={() => setSeed(null)} />
          </Panel>
          <Panel title={S.unmappedTitle} landmark="region">
            <UnmappedPanel domain={domainId} onAdd={setSeed} />
          </Panel>
          <Panel title="Propose lineage push" landmark="region">
            <LineagePushPanel domain={domainId} />
          </Panel>
        </>
      )}
    </PageTemplate>
  );
}
