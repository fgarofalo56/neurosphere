import { Button, Checkbox, Field, Input, Select } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { DataTable, LoadingState, StatusPill } from "../../../design-system";
import { ChangeConfirmDialog } from "../../governed-change";
import { QueryErrorState, changeErrorText } from "../shared/AdminStates";
import { requestFormProblem, targetSummary } from "./forms";
import { useInvalidateLifecycle, useRequests, useSubmitRequest } from "./hooks";
import { LIFECYCLE_STRINGS, outcomeText } from "./strings";
import type { ActionKind, RequestAccepted, SubmitRequestVars, WorkerMode } from "./types";

const S = LIFECYCLE_STRINGS.requests;
const ACTIONS: readonly ActionKind[] = ["erase_subject", "pseudonymize", "delete"];
const EMPTY: SubmitRequestVars = {
  action: "erase_subject",
  targetKind: "",
  container: "",
  recordId: "",
  subjectId: "",
  dryRun: true,
};

/**
 * Submit and follow lifecycle requests. Dry run is on by default; turning it off needs the action
 * typed back. The list shows the digest of a subject id and the outcome fields in plain words,
 * never an id or a record body. Pseudonymization is never labelled as deletion.
 */
export function RequestsPanel({ mode }: { readonly mode: WorkerMode }): ReactElement {
  const query = useRequests();
  const submit = useSubmitRequest();
  const invalidate = useInvalidateLifecycle();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<SubmitRequestVars>(EMPTY);
  const [typed, setTyped] = useState("");
  const [result, setResult] = useState<RequestAccepted | null>(null);

  const close = (): void => {
    setOpen(false);
    submit.reset();
  };

  if (query.isError) {
    return (
      <QueryErrorState
        error={query.error}
        onRetry={() => void query.refetch()}
        testIdPrefix="requests-"
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="requests-loading">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  }
  const rows = query.data.data;
  const problem = requestFormProblem(form);
  const confirmed = form.dryRun || typed === form.action;
  const valid = problem === null && confirmed;

  return (
    <section aria-label={S.title} data-testid="requests-panel">
      <h2>{S.title}</h2>
      <p>{S.dataClassNote}</p>
      <Button
        appearance="primary"
        onClick={() => {
          close();
          setResult(null);
          setForm(EMPTY);
          setTyped("");
          setOpen(true);
        }}
      >
        {S.submit}
      </Button>
      {result === null ? null : (
        <div role="status" data-testid="request-result">
          <span>{result.deduplicated ? S.deduplicated : S.recorded}</span>
          {mode === "dry_run" ? <span> {S.recordedDryRunWorker}</span> : null}
        </div>
      )}
      {rows.length === 0 ? (
        <p data-testid="requests-empty">{S.empty}</p>
      ) : (
        <DataTable
          label={S.title}
          rows={rows}
          getRowId={(row) => row.request_id}
          getRowProps={() => ({ "data-testid": "request-row" })}
          columns={[
            {
              key: "action",
              header: S.headers.action,
              render: (row) => LIFECYCLE_STRINGS.actions[row.action],
            },
            {
              key: "state",
              header: S.headers.state,
              render: (row) => LIFECYCLE_STRINGS.states[row.state],
            },
            {
              key: "mode",
              header: S.headers.mode,
              render: (row) => (
                <StatusPill
                  label={row.dry_run ? S.dryRun : S.real}
                  tone={row.dry_run ? "info" : "warning"}
                />
              ),
            },
            {
              key: "target",
              header: S.headers.target,
              render: (row) => row.target_summary ?? S.none,
            },
            {
              key: "subject",
              header: S.headers.subject,
              render: (row) => (row.subject_ref === null ? S.none : <code>{row.subject_ref}</code>),
            },
            {
              key: "outcome",
              header: S.headers.outcome,
              render: (row) => (
                <span data-testid="request-outcome">
                  {row.outcome === null
                    ? LIFECYCLE_STRINGS.states[row.state]
                    : outcomeText(row.outcome)}
                </span>
              ),
            },
            { key: "submitted", header: S.headers.submitted, render: (row) => row.submitted_at },
          ]}
        />
      )}

      {open ? (
        <ChangeConfirmDialog
          open
          title={form.dryRun ? S.dialogTitle : S.dialogTitleReal}
          target={targetSummary(form)}
          version="new request"
          diff={[
            { field: "action", before: "none", after: LIFECYCLE_STRINGS.actions[form.action] },
            { field: "run", before: "none", after: form.dryRun ? S.dryRun : S.real },
            {
              field: "effect",
              before: "no request",
              after: form.dryRun ? S.dryRunEffect : S.realEffect,
            },
          ]}
          reasonMode="code"
          controlsValid={valid}
          reasonNote={problem === null ? undefined : S[problem]}
          submitting={submit.isPending}
          error={submit.isError ? changeErrorText(submit.error) : undefined}
          controls={
            <>
              <Field label={S.fields.action} required>
                <Select
                  value={form.action}
                  onChange={(_e, d) => setForm({ ...form, action: d.value as ActionKind })}
                >
                  {ACTIONS.map((a) => (
                    <option key={a} value={a}>
                      {LIFECYCLE_STRINGS.actions[a]}
                    </option>
                  ))}
                </Select>
              </Field>
              {form.action === "erase_subject" ? (
                <Field label={S.fields.subjectId} hint={S.subjectNote} required>
                  <Input
                    value={form.subjectId}
                    onChange={(_e, d) => setForm({ ...form, subjectId: d.value })}
                  />
                </Field>
              ) : (
                <>
                  <Field label={S.fields.targetKind} required>
                    <Input
                      value={form.targetKind}
                      onChange={(_e, d) => setForm({ ...form, targetKind: d.value })}
                    />
                  </Field>
                  <Field label={S.fields.container} required>
                    <Input
                      value={form.container}
                      onChange={(_e, d) => setForm({ ...form, container: d.value })}
                    />
                  </Field>
                  <Field label={S.fields.recordId} required>
                    <Input
                      value={form.recordId}
                      onChange={(_e, d) => setForm({ ...form, recordId: d.value })}
                    />
                  </Field>
                </>
              )}
              <Checkbox
                label={S.fields.dryRun}
                checked={form.dryRun}
                onChange={(_e, d) => {
                  setForm({ ...form, dryRun: d.checked === true });
                  setTyped("");
                }}
              />
              {form.dryRun ? null : (
                <Field label={S.typeToConfirm(form.action)} required>
                  <Input
                    value={typed}
                    onChange={(_e, d) => setTyped(d.value)}
                    data-testid="typed-confirmation"
                  />
                </Field>
              )}
            </>
          }
          onSubmit={() =>
            submit.mutate(form, {
              onSuccess: (response) => {
                setResult(response.data);
                setOpen(false);
                void invalidate();
              },
            })
          }
          onClose={close}
        />
      ) : null}
    </section>
  );
}
