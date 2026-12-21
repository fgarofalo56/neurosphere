import { Button, Field, Input } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { DataTable, LoadingState } from "../../../design-system";
import { ChangeConfirmDialog, type ChangeDiffRow } from "../../governed-change";
import { QueryErrorState, changeErrorText } from "../shared/AdminStates";
import { useHolds, useInvalidateLifecycle, usePlaceHold, useReleaseHold } from "./hooks";
import { holdFormValid } from "./forms";
import { LIFECYCLE_STRINGS } from "./strings";
import type { HoldView, PlaceHoldVars } from "./types";

const S = LIFECYCLE_STRINGS.holds;
const EMPTY: PlaceHoldVars = {
  reasonCode: "",
  targetKind: "",
  recordId: "",
  subjectId: "",
  dataClass: "",
};

type Dialog = { readonly kind: "place" } | { readonly kind: "release"; readonly hold: HoldView };

function selectorsText(hold: HoldView): string {
  const parts: string[] = [];
  if (hold.target_kind !== null) parts.push(`target kind ${hold.target_kind}`);
  if (hold.record_id !== null) parts.push(`record ${hold.record_id}`);
  if (hold.data_class !== null) parts.push(`data class ${hold.data_class}`);
  return parts.length === 0 ? S.unscoped : parts.join(", ");
}

function selectorDiff(form: PlaceHoldVars): ChangeDiffRow[] {
  const rows: ChangeDiffRow[] = [];
  const add = (field: string, value: string): void => {
    if (value !== "") rows.push({ field, before: S.unscoped, after: value });
  };
  add(S.fields.targetKind, form.targetKind);
  add(S.fields.recordId, form.recordId);
  add(S.fields.subjectId, form.subjectId);
  add(S.fields.dataClass, form.dataClass);
  rows.push({ field: "effect", before: "no hold", after: S.effect });
  return rows;
}

/** Place and release legal holds through the governed confirm dialog. */
export function HoldsPanel(): ReactElement {
  const query = useHolds();
  const place = usePlaceHold();
  const release = useReleaseHold();
  const invalidate = useInvalidateLifecycle();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [form, setForm] = useState<PlaceHoldVars>(EMPTY);
  const [typed, setTyped] = useState("");
  const [done, setDone] = useState<string | null>(null);

  const close = (): void => {
    setDialog(null);
    place.reset();
    release.reset();
  };
  const finish = (message: string): void => {
    setDone(message);
    setDialog(null);
    void invalidate();
  };

  if (query.isError) {
    return (
      <QueryErrorState
        error={query.error}
        onRetry={() => void query.refetch()}
        testIdPrefix="holds-"
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="holds-loading">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  }
  const holds = query.data.data;
  const valid = holdFormValid(form);

  return (
    <section aria-label={S.title} data-testid="holds-panel">
      <h2>{S.title}</h2>
      <p>{S.interactionNote}</p>
      <Button
        appearance="primary"
        onClick={() => {
          close();
          setDone(null);
          setForm(EMPTY);
          setDialog({ kind: "place" });
        }}
      >
        {S.place}
      </Button>
      {done === null ? null : (
        <div role="status" data-testid="holds-done">
          {done}
        </div>
      )}
      {holds.length === 0 ? (
        <p data-testid="holds-empty">{S.empty}</p>
      ) : (
        <DataTable
          label={S.title}
          rows={holds}
          getRowId={(row) => row.hold_id}
          getRowProps={() => ({ "data-testid": "hold-row" })}
          columns={[
            {
              key: "id",
              header: S.headers.id,
              render: (row) => <code data-slot="entity-id">{row.hold_id}</code>,
            },
            { key: "reason", header: S.headers.reason, render: (row) => row.reason_code },
            { key: "selectors", header: S.headers.selectors, render: selectorsText },
            {
              key: "subject",
              header: S.headers.subject,
              render: (row) =>
                row.subject_ref === null ? S.unscoped : <code>{row.subject_ref}</code>,
            },
            { key: "placed", header: S.headers.placed, render: (row) => row.placed_at },
            {
              key: "actions",
              header: S.headers.actions,
              render: (row) => (
                <Button
                  size="small"
                  aria-label={`${S.release} ${row.hold_id}`}
                  onClick={() => {
                    close();
                    setDone(null);
                    setTyped("");
                    setDialog({ kind: "release", hold: row });
                  }}
                >
                  {S.release}
                </Button>
              ),
            },
          ]}
        />
      )}

      {dialog?.kind === "place" ? (
        <ChangeConfirmDialog
          open
          title={S.placeTitle}
          target="new legal hold"
          version="none (new hold)"
          diff={selectorDiff(form)}
          reasonMode="code"
          controlsValid={valid}
          reasonNote={valid ? S.effect : S.selectorHint}
          submitting={place.isPending}
          error={place.isError ? changeErrorText(place.error) : undefined}
          controls={
            <>
              <Field label={S.fields.reason} required>
                <Input
                  value={form.reasonCode}
                  onChange={(_e, d) => setForm({ ...form, reasonCode: d.value })}
                />
              </Field>
              <Field label={S.fields.targetKind}>
                <Input
                  value={form.targetKind}
                  onChange={(_e, d) => setForm({ ...form, targetKind: d.value })}
                />
              </Field>
              <Field label={S.fields.recordId}>
                <Input
                  value={form.recordId}
                  onChange={(_e, d) => setForm({ ...form, recordId: d.value })}
                />
              </Field>
              <Field label={S.fields.subjectId}>
                <Input
                  value={form.subjectId}
                  onChange={(_e, d) => setForm({ ...form, subjectId: d.value })}
                />
              </Field>
              <Field label={S.fields.dataClass}>
                <Input
                  value={form.dataClass}
                  onChange={(_e, d) => setForm({ ...form, dataClass: d.value })}
                />
              </Field>
              {valid ? null : <p data-testid="hold-no-selector">{S.noSelector}</p>}
            </>
          }
          onSubmit={() => place.mutate(form, { onSuccess: () => finish(S.placed) })}
          onClose={close}
        />
      ) : null}

      {dialog?.kind === "release" ? (
        <ChangeConfirmDialog
          open
          title={S.releaseTitle}
          target={dialog.hold.hold_id}
          version="active"
          diff={[
            { field: "status", before: "active", after: "released" },
            { field: "effect", before: "records are held", after: S.releaseEffect },
          ]}
          reasonMode="code"
          controlsValid={typed === S.releaseWord}
          reasonNote={S.releaseEffect}
          submitting={release.isPending}
          error={release.isError ? changeErrorText(release.error) : undefined}
          controls={
            <Field label={S.releaseConfirm} required>
              <Input value={typed} onChange={(_e, d) => setTyped(d.value)} />
            </Field>
          }
          onSubmit={() =>
            release.mutate(dialog.hold.hold_id, { onSuccess: () => finish(S.released) })
          }
          onClose={close}
        />
      ) : null}
    </section>
  );
}
