import { Button, Dropdown, Field, Option, makeStyles, tokens } from "@fluentui/react-components";
import { useMemo, useState, type ReactElement } from "react";
import {
  DataTable,
  EmptyStateWithNext,
  ErrorState,
  LoadingState,
  Panel,
  StatusPill,
  Timestamp,
} from "../../../design-system";
import type { CatalogEntityView } from "../explorerTypes";
import { DeclaredScopes } from "./DeclaredScopes";
import { RevisionDiff } from "./RevisionDiff";
import { isRevisionsUnavailable, useRevisions, type RevisionItem } from "./hooks";
import { HISTORY_STRINGS } from "./strings";

const H = HISTORY_STRINGS;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  row: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-end",
    columnGap: tokens.spacingHorizontalM,
  },
});

type Row =
  | { readonly kind: "revision"; readonly version: number; readonly item: RevisionItem }
  | { readonly kind: "gap"; readonly version: number };

/** Stored revisions and gap markers interleaved by version, newest first. */
export function buildRows(items: readonly RevisionItem[], gaps: readonly number[]): readonly Row[] {
  const rows: Row[] = [
    ...items.map((item) => ({
      kind: "revision" as const,
      version: item.revision.entity_version,
      item,
    })),
    ...[...new Set(gaps)].map((version) => ({ kind: "gap" as const, version })),
  ];
  return rows.sort((a, b) => b.version - a.version);
}

function VersionPicker(props: {
  readonly label: string;
  readonly testId: string;
  readonly versions: readonly number[];
  readonly value: number | null;
  readonly onChange: (value: number | null) => void;
}): ReactElement {
  const { label, testId, versions, value, onChange } = props;
  return (
    <Field label={label}>
      <Dropdown
        data-testid={testId}
        placeholder={H.choose}
        value={value === null ? "" : String(value)}
        selectedOptions={value === null ? [] : [String(value)]}
        onOptionSelect={(_e, d) =>
          onChange(d.optionValue === undefined ? null : Number(d.optionValue))
        }
      >
        {versions.map((v) => (
          <Option key={v} value={String(v)}>
            {String(v)}
          </Option>
        ))}
      </Dropdown>
    </Field>
  );
}

/**
 * The entity's revision history and a two-version diff (PRP-76). Revisions come from
 * `GET /api/v1/catalog/versions`; a version with no stored revision is shown as a gap, and an
 * entity written before revisions existed shows one `reconstructed` revision.
 */
export function HistoryTab({ entity }: { readonly entity: CatalogEntityView }): ReactElement {
  const styles = useStyles();
  const revisions = useRevisions(entity.id);
  const [from, setFrom] = useState<number | null>(null);
  const [to, setTo] = useState<number | null>(null);
  const items = useMemo(
    () => (revisions.data?.pages ?? []).flatMap((page) => page.items),
    [revisions.data],
  );
  const gaps = useMemo(
    () => (revisions.data?.pages ?? []).flatMap((page) => page.gaps),
    [revisions.data],
  );
  const rows = useMemo(() => buildRows(items, gaps), [items, gaps]);
  const pickable = items
    .filter((i) => !i.reconstructed)
    .map((i) => i.revision.entity_version)
    .sort((a, b) => a - b);

  let content: ReactElement;
  if (revisions.isError) {
    content = isRevisionsUnavailable(revisions.error) ? (
      <EmptyStateWithNext
        title={H.unavailableTitle}
        description={H.unavailable}
        next={{ label: H.enableLink, to: "/admin/system" }}
        testId="history-unavailable"
      />
    ) : (
      <ErrorState
        title={H.failed}
        onRetry={() => void revisions.refetch()}
        testId="history-error"
      />
    );
  } else if (revisions.data === undefined) {
    content = <LoadingState label={H.loading} rows={4} />;
  } else if (rows.length === 0) {
    content = <EmptyStateWithNext title={H.empty} nextText={H.emptyNext} testId="history-empty" />;
  } else {
    content = (
      <>
        <DataTable
          label={H.listTitle}
          rows={rows}
          getRowId={(r) => `${r.kind}:${String(r.version)}`}
          getRowProps={(r) => ({
            "data-testid": r.kind === "gap" ? "history-gap" : "history-row",
            "data-version": String(r.version),
          })}
          columns={[
            {
              key: "version",
              header: H.columns.version,
              render: (r) => String(r.version),
            },
            {
              key: "operation",
              header: H.columns.operation,
              render: (r) => (r.kind === "gap" ? "-" : r.item.revision.operation),
            },
            {
              key: "recorded_at",
              header: H.columns.recordedAt,
              render: (r) =>
                r.kind === "gap" ? "-" : <Timestamp value={r.item.revision.recorded_at} />,
            },
            {
              key: "recorded_by",
              header: H.columns.recordedBy,
              render: (r) => (r.kind === "gap" ? "-" : (r.item.revision.recorded_by ?? H.system)),
            },
            {
              key: "fields",
              header: H.columns.changedFields,
              render: (r) =>
                r.kind === "gap"
                  ? "-"
                  : r.item.revision.changed_fields.length === 0
                    ? H.noFields
                    : r.item.revision.changed_fields.join(", "),
            },
            {
              key: "notes",
              header: H.columns.notes,
              render: (r) =>
                r.kind === "gap" ? (
                  <span data-testid="history-gap-note">
                    <StatusPill label={H.gapBadge} tone="warning" /> {H.gapRow(r.version)}
                  </span>
                ) : r.item.reconstructed ? (
                  <StatusPill
                    label={H.reconstructedBadge}
                    tone="info"
                    testId="history-reconstructed"
                  />
                ) : (
                  ""
                ),
            },
          ]}
        />
        {items.some((i) => i.reconstructed) ? (
          <p data-testid="history-reconstructed-note">{H.reconstructedNote}</p>
        ) : null}
        {revisions.hasNextPage ? (
          <Button
            data-testid="history-load-more"
            disabled={revisions.isFetchingNextPage}
            onClick={() => void revisions.fetchNextPage()}
          >
            {H.loadMore}
          </Button>
        ) : null}
      </>
    );
  }

  const unavailable = revisions.isError && isRevisionsUnavailable(revisions.error);
  return (
    <div className={styles.stack} data-testid="history-tab">
      <Panel title={H.title}>{content}</Panel>
      {unavailable ? null : (
        <Panel title={H.diffTitle}>
          <div className={styles.row}>
            <VersionPicker
              label={H.fromLabel}
              testId="diff-from"
              versions={pickable}
              value={from}
              onChange={setFrom}
            />
            <VersionPicker
              label={H.toLabel}
              testId="diff-to"
              versions={pickable}
              value={to}
              onChange={setTo}
            />
          </div>
          <RevisionDiff entityId={entity.id} from={from} to={to} />
          <DeclaredScopes entityId={entity.id} />
        </Panel>
      )}
    </div>
  );
}
