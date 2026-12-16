import { Button, Field, Input, Select } from "@fluentui/react-components";
import { useState, type ReactElement, type ReactNode } from "react";
import { type ApiError } from "../../../api/index.js";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
} from "../../../design-system";
import { QueryErrorState } from "../shared/AdminStates";
import { useQuarantineList, useQuarantineRecord, type QuarantineFilters } from "./hooks";
import { QUARANTINE_STRINGS as S, REASON_TEXT, reasonText } from "./strings";
import { QUARANTINE_REASONS, type QuarantineRecord } from "./types";
import { ADMIN_NEXT } from "../shared/nextSteps";

export const QUARANTINE_UNCONFIGURED = "quarantine_unconfigured";
export const QUARANTINE_NOT_FOUND = "quarantine_record_not_found";

const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const NO_FILTERS: QuarantineFilters = { reason: "", date: "" };

function Loading({ label }: { readonly label: string }): ReactElement {
  return (
    <div aria-busy="true" data-testid="loading-state">
      <LoadingState label={label} rows={3} />
    </div>
  );
}

function reasonOf(error: ApiError): string | undefined {
  return error.problem?.reason;
}

function ReasonGuide(): ReactElement {
  return (
    <dl data-testid="quarantine-reason-guide">
      {QUARANTINE_REASONS.map((code) => (
        <div key={code}>
          <dt>
            <code>{code}</code>
          </dt>
          <dd>{REASON_TEXT[code]}</dd>
        </div>
      ))}
    </dl>
  );
}

function Field2({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ReplayCommand({ docId }: { readonly docId: string }): ReactElement {
  return (
    <section aria-label={S.replayTitle} data-testid="quarantine-replay">
      <h4>{S.replayTitle}</h4>
      <p>{S.replayDryRunHint}</p>
      <pre tabIndex={0} aria-label="Dry run command" data-testid="quarantine-replay-dry-run">
        <code>{S.replayDryRun(docId)}</code>
      </pre>
      <pre tabIndex={0} aria-label="Replay command" data-testid="quarantine-replay-command">
        <code>{S.replayCommand(docId)}</code>
      </pre>
    </section>
  );
}

function PayloadView({ record }: { readonly record: QuarantineRecord }): ReactElement {
  if (record.payload !== null) {
    return (
      <pre tabIndex={0} aria-label={S.payloadTitle} data-testid="quarantine-payload">
        <code>{JSON.stringify(record.payload, null, 2)}</code>
      </pre>
    );
  }
  if (record.payload_sha256 !== null || record.payload_bytes !== null) {
    return (
      <div data-testid="quarantine-payload-hash">
        <p>{S.payloadHashOnly}</p>
        <dl>
          <Field2 label={S.fields.sha256}>
            <code data-testid="quarantine-sha256">{record.payload_sha256 ?? S.none}</code>
          </Field2>
          <Field2 label={S.fields.size}>
            <span data-testid="quarantine-size">
              {record.payload_bytes === null ? S.none : S.bytes(record.payload_bytes)}
            </span>
          </Field2>
        </dl>
      </div>
    );
  }
  return <p data-testid="quarantine-payload-missing">{S.payloadMissing}</p>;
}

function RecordFields({ record }: { readonly record: QuarantineRecord }): ReactElement {
  const F = S.fields;
  return (
    <div data-testid="quarantine-detail">
      <dl>
        <Field2 label={F.docId}>
          <code>{record.doc_id}</code>
        </Field2>
        <Field2 label={F.reason}>
          <code>{record.reason}</code>
        </Field2>
        <Field2 label={F.meaning}>{reasonText(record.reason)}</Field2>
        <Field2 label={F.attempts}>{record.attempts}</Field2>
        <Field2 label={F.quarantinedAt}>{record.quarantined_at}</Field2>
        <Field2 label={F.source}>{record.source_id ?? S.none}</Field2>
        <Field2 label={F.event}>{record.event_id ?? S.none}</Field2>
        <Field2 label={F.replayed}>{record.replayed ? S.yes : S.no}</Field2>
        <Field2 label={F.customer}>{record.customer_id ?? S.none}</Field2>
        <Field2 label={F.partition}>{record.partition_id}</Field2>
        <Field2 label={F.offset}>{record.offset}</Field2>
        <Field2 label={F.sequence}>{record.sequence_number}</Field2>
        <Field2 label={F.enqueued}>{record.enqueued_time}</Field2>
      </dl>
      <h4>{S.payloadTitle}</h4>
      <PayloadView record={record} />
      <ReplayCommand docId={record.doc_id} />
    </div>
  );
}

function DetailPanel({
  docId,
  onClose,
}: {
  readonly docId: string;
  readonly onClose: () => void;
}): ReactElement {
  const query = useQuarantineRecord(docId);
  let body: ReactElement;
  if (query.isError) {
    body =
      reasonOf(query.error) === QUARANTINE_NOT_FOUND ? (
        <p data-testid="quarantine-record-not-found">{S.recordNotFound}</p>
      ) : (
        <QueryErrorState
          error={query.error}
          onRetry={() => void query.refetch()}
          testIdPrefix="detail-"
        />
      );
  } else if (query.isPending) {
    body = <Loading label={S.loadingRecord} />;
  } else {
    body = <RecordFields record={query.data.data} />;
  }
  return (
    <Panel
      title={S.detailTitle}
      landmark="region"
      actions={
        <Button size="small" onClick={onClose}>
          {S.closeDetail}
        </Button>
      }
    >
      {body}
    </Panel>
  );
}

function FilterBar({
  applied,
  onApply,
}: {
  readonly applied: QuarantineFilters;
  readonly onApply: (next: QuarantineFilters) => void;
}): ReactElement {
  const [draft, setDraft] = useState<QuarantineFilters>(applied);
  const [dateError, setDateError] = useState(false);
  return (
    <form
      aria-label={S.listTitle}
      data-testid="quarantine-filters"
      onSubmit={(event) => {
        event.preventDefault();
        // The API takes YYYY-MM-DD only. A native date input is avoided: its month, day and year
        // segments are one element, which a Tab sweep reads as a keyboard trap.
        const valid = draft.date === "" || DATE_PATTERN.test(draft.date);
        setDateError(!valid);
        if (valid) onApply(draft);
      }}
    >
      <Field label={S.filterReason}>
        <Select value={draft.reason} onChange={(_e, d) => setDraft({ ...draft, reason: d.value })}>
          <option value="">{S.allReasons}</option>
          {QUARANTINE_REASONS.map((code) => (
            <option key={code} value={code}>
              {code}
            </option>
          ))}
        </Select>
      </Field>
      <Field
        label={S.filterDate}
        hint={S.dateHint}
        validationState={dateError ? "error" : "none"}
        {...(dateError ? { validationMessage: S.dateInvalid } : {})}
      >
        <Input
          placeholder="YYYY-MM-DD"
          value={draft.date}
          onChange={(_e, d) => setDraft({ ...draft, date: d.value })}
        />
      </Field>
      <Button type="submit" appearance="primary">
        {S.apply}
      </Button>
      <Button
        type="button"
        onClick={() => {
          setDraft(NO_FILTERS);
          setDateError(false);
          onApply(NO_FILTERS);
        }}
      >
        {S.clear}
      </Button>
    </form>
  );
}

function ListPanel({
  filters,
  onSelect,
}: {
  readonly filters: QuarantineFilters;
  readonly onSelect: (docId: string) => void;
}): ReactElement {
  // A cursor stack: the last entry is the page on screen, `null` is the first page.
  const [cursors, setCursors] = useState<readonly (string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1] ?? null;
  const query = useQuarantineList(filters, cursor);
  if (query.isError) {
    if (reasonOf(query.error) === QUARANTINE_UNCONFIGURED) {
      return (
        <div data-testid="quarantine-not-configured">
          <EmptyStateWithNext
            title={S.notConfigured}
            next={ADMIN_NEXT.system}
            description={S.notConfiguredHint}
          />
        </div>
      );
    }
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) return <Loading label={S.loadingList} />;
  const page = query.data.data;
  const H = S.headers;
  return (
    <>
      {page.truncated ? <p data-testid="quarantine-truncated">{S.truncated}</p> : null}
      {page.items.length === 0 ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext
            title={S.empty}
            next={ADMIN_NEXT.coverage}
            description={S.emptyHint}
          />
        </div>
      ) : (
        <DataTable
          label={S.listTitle}
          rows={[...page.items]}
          getRowId={(row) => row.doc_id}
          getRowProps={() => ({ "data-testid": "quarantine-row" })}
          columns={[
            {
              key: "reason",
              header: H.reason,
              render: (row) => (
                <>
                  <code>{row.reason}</code>
                  <br />
                  <span>{reasonText(row.reason)}</span>
                </>
              ),
            },
            { key: "at", header: H.quarantinedAt, render: (row) => row.quarantined_at },
            { key: "source", header: H.source, render: (row) => row.source_id ?? S.none },
            { key: "event", header: H.event, render: (row) => row.event_id ?? S.none },
            { key: "attempts", header: H.attempts, render: (row) => row.attempts },
            {
              key: "replayed",
              header: H.replayed,
              render: (row) => (
                <StatusPill
                  label={row.replayed ? S.yes : S.no}
                  tone={row.replayed ? "success" : "neutral"}
                />
              ),
            },
            {
              key: "actions",
              header: H.actions,
              render: (row) => (
                <Button
                  size="small"
                  aria-label={`${S.view} ${row.doc_id}`}
                  onClick={() => onSelect(row.doc_id)}
                >
                  {S.view}
                </Button>
              ),
            },
          ]}
        />
      )}
      <nav aria-label="Quarantine pages">
        <Button disabled={cursors.length <= 1} onClick={() => setCursors(cursors.slice(0, -1))}>
          {S.previous}
        </Button>
        <span data-testid="quarantine-page-number">{S.pageLabel(cursors.length)}</span>
        <Button
          disabled={page.next_cursor === null}
          onClick={() => {
            if (page.next_cursor !== null) setCursors([...cursors, page.next_cursor]);
          }}
        >
          {S.next}
        </Button>
      </nav>
    </>
  );
}

/**
 * Quarantine (PRP-79 item 4). Read-only: the records the pipeline set aside, filterable by
 * reason and date, each with a body-free detail. Replay is the operator CLI; this page shows the
 * command text and never offers a replay action. Only the fields named in `types` are rendered,
 * and the payload is shown as formatted text, never as markup.
 */
export function QuarantinePage(): ReactElement {
  const [filters, setFilters] = useState<QuarantineFilters>(NO_FILTERS);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <PageTemplate title={S.title} summary={S.description} help={S.descriptionHelp} layout="stack">
      <p data-testid="quarantine-replay-cli-note">{S.replayNote}</p>
      <Panel title={S.reasonsTitle}>
        <ReasonGuide />
      </Panel>
      <Panel title={S.listTitle}>
        <FilterBar applied={filters} onApply={setFilters} />
        {/* Re-keyed so a filter change starts again at the first page. */}
        <ListPanel
          key={`${filters.reason}|${filters.date}`}
          filters={filters}
          onSelect={setSelected}
        />
      </Panel>
      {selected === null ? null : (
        <DetailPanel docId={selected} onClose={() => setSelected(null)} />
      )}
    </PageTemplate>
  );
}
