import { Button, Field, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { useSelectedDomain } from "../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  EntityName,
  LoadingState,
  PageTemplate,
  Panel,
  type DataTableColumn,
} from "../../design-system";
import { NotEnabledState } from "../governance/shared/states";
import { useAttest, useObligations } from "./data";
import { AttestationProblem, StatusText, WriteError } from "./parts";
import { KIND_LABELS, KIND_STATEMENTS, STATEMENT_LABELS, STRINGS, labelOf } from "./strings";
import type { ObligationView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  form: { display: "grid", rowGap: tokens.spacingVerticalM, maxWidth: "520px" },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

/** The statement form of one obligation: an attested record is corrected, never edited. */
function AttestForm({
  domainId,
  item,
  onDone,
}: {
  readonly domainId: string;
  readonly item: ObligationView;
  readonly onDone: () => void;
}): ReactElement {
  const styles = useStyles();
  const attest = useAttest();
  const statements = KIND_STATEMENTS[item.attestation_kind] ?? [];
  const [statement, setStatement] = useState(statements[0] ?? "still_owned");
  const sealed = item.status === "attested" || item.status === "waived";
  const submit = async (): Promise<void> => {
    try {
      await attest.mutateAsync({
        domainId,
        attestationId: item.attestation_id,
        etag: item.etag,
        body: { statement_code: statement, correct: sealed },
      });
      onDone();
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <Panel title={sealed ? STRINGS.correct : STRINGS.attest} landmark="region">
      <form
        className={styles.form}
        data-testid="attest-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {sealed ? <p className={styles.muted}>{STRINGS.sealedNote}</p> : null}
        {item.curator_attests && !item.is_mine ? (
          <p className={styles.muted}>{STRINGS.curatorNote}</p>
        ) : null}
        <Field label={STRINGS.statementLabel}>
          <Select
            data-testid="statement-select"
            value={statement}
            onChange={(_e, d) => setStatement(d.value)}
          >
            {statements.map((s) => (
              <option key={s} value={s}>
                {labelOf(STATEMENT_LABELS, s)}
              </option>
            ))}
          </Select>
        </Field>
        <WriteError error={attest.error} />
        <div className={styles.actions}>
          <Button appearance="primary" type="submit" disabled={attest.isPending}>
            {attest.isPending ? STRINGS.working : sealed ? STRINGS.confirmCorrect : STRINGS.confirm}
          </Button>
          <Button type="button" onClick={onDone}>
            {STRINGS.cancel}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function MineList({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const query = useObligations({ domainId, mine: true, campaignId: "" });
  const [open, setOpen] = useState<string | null>(null);
  if (query.isError) {
    return (
      <AttestationProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={3} />
      </div>
    );
  }
  if (!query.data.available) {
    return (
      <NotEnabledState
        what={STRINGS.notEnabled}
        testId="attestation-off"
        detail={`(${query.data.unavailable_reason ?? "attestation_unconfigured"})`}
      />
    );
  }
  const items = query.data.items;
  if (items.length === 0) {
    return (
      <EmptyStateWithNext
        testId="empty-state"
        title={STRINGS.mineEmptyTitle}
        description={STRINGS.mineEmptyBody}
        nextText={STRINGS.mineEmptyNext}
      />
    );
  }
  const selected = items.find((i) => i.attestation_id === open) ?? null;
  const columns: readonly DataTableColumn<ObligationView>[] = [
    {
      key: "subject",
      header: STRINGS.columns.subject,
      minWidth: "260px",
      render: (i) => <EntityName id={i.subject_id} />,
    },
    {
      key: "kind",
      header: STRINGS.columns.kind,
      render: (i) => labelOf(KIND_LABELS, i.attestation_kind),
    },
    { key: "due", header: STRINGS.columns.due, render: (i) => i.due_at },
    {
      key: "status",
      header: STRINGS.columns.status,
      render: (i) => <StatusText status={i.status} />,
    },
    {
      key: "statement",
      header: STRINGS.columns.statement,
      render: (i) => (i.statement_code === null ? "" : labelOf(STATEMENT_LABELS, i.statement_code)),
    },
    {
      key: "actions",
      header: STRINGS.columns.actions,
      render: (i) =>
        i.status === "waived" ? null : (
          <Button size="small" data-testid="open-attest" onClick={() => setOpen(i.attestation_id)}>
            {i.status === "attested" ? STRINGS.correct : STRINGS.attest}
          </Button>
        ),
    },
  ];
  return (
    <div className={styles.stack}>
      <DataTable
        label={STRINGS.tableLabel}
        columns={columns}
        rows={items}
        getRowId={(i) => i.attestation_id}
        getRowProps={() => ({ "data-testid": "attestation-row" })}
      />
      {query.data.truncated ? <p className={styles.muted}>{STRINGS.truncated}</p> : null}
      {selected !== null ? (
        <AttestForm
          key={selected.attestation_id + selected.etag}
          domainId={domainId}
          item={selected}
          onDone={() => setOpen(null)}
        />
      ) : null}
    </div>
  );
}

/** What the signed-in person is asked to attest in the selected domain. */
export function MyAttestationsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate
      title={STRINGS.mineTitle}
      summary={STRINGS.mineSummary}
      data-testid="my-attestations-page"
    >
      {domainId === "" ? (
        <EmptyStateWithNext
          testId="domain-required"
          title={STRINGS.domainRequired}
          nextText={STRINGS.domainNext}
        />
      ) : (
        <MineList key={domainId} domainId={domainId} />
      )}
    </PageTemplate>
  );
}
