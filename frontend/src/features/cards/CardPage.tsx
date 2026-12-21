import { Button, Field, Input, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { useSelectedDomain } from "../../app/domain";
import { useDerivedAccess } from "../../app/derivedAccess";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  type DataTableColumn,
} from "../../design-system";
import { entityHref } from "../catalog/paths";
import { saveBlob, useCard, useExportCard } from "./data";
import { CardProblem, EntityId, WithIds, WriteError } from "./parts";
import { CARD_KINDS, KIND_PARAM, SUBJECT_PARAM, isCardKind, type CardKind } from "./paths";
import { RecordSafetyDialog } from "./RecordSafetyDialog";
import { SafetyRecordsTable } from "./SafetyRecordsTable";
import { KIND_LABELS, SOURCE_LABELS, STRINGS, labelOf } from "./strings";
import type { CardField, CardView } from "./types";

const C = STRINGS.card;

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  form: {
    display: "grid",
    gridTemplateColumns: "minmax(0, 12rem) minmax(0, 1fr) auto",
    columnGap: tokens.spacingHorizontalM,
    alignItems: "end",
  },
  actions: { display: "flex", columnGap: tokens.spacingHorizontalS, flexWrap: "wrap" },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  note: {
    margin: 0,
    paddingBlock: tokens.spacingVerticalS,
    fontWeight: tokens.fontWeightSemibold,
  },
});

function SourceCell({
  field,
  domainId,
}: {
  readonly field: CardField;
  readonly domainId: string;
}): ReactElement {
  if (field.source_kind === "not_recorded" || field.source_ref === null) {
    return <span>{C.notRecorded}</span>;
  }
  const label = labelOf(SOURCE_LABELS, field.source_kind);
  const ref = field.source_ref;
  if (field.source_kind === "catalog" && ref.includes(":")) {
    return (
      <span>
        {label}: <Link to={entityHref(ref)}>{<EntityId id={ref} />}</Link>
      </span>
    );
  }
  if (field.source_kind === "risk") {
    return (
      <span>
        {label}:{" "}
        <Link to={`/risk?domain_id=${encodeURIComponent(domainId)}`}>
          <WithIds text={ref} />
        </Link>
      </span>
    );
  }
  return (
    <span>
      {label}: <WithIds text={ref} />
    </span>
  );
}

function FieldsTable({
  card,
  domainId,
}: {
  readonly card: CardView;
  readonly domainId: string;
}): ReactElement {
  const columns: readonly DataTableColumn<CardField>[] = [
    {
      key: "field",
      header: C.field,
      minWidth: "200px",
      render: (f) => card.labels[f.field_id] ?? f.field_id,
    },
    {
      key: "value",
      header: C.value,
      minWidth: "320px",
      render: (f) =>
        f.value === null ? (
          C.notRecorded
        ) : (
          <span>
            <WithIds text={f.value} />
            {card.customer_authored.includes(f.field_id) ? ` (${C.customerAuthored})` : ""}
          </span>
        ),
    },
    {
      key: "source",
      header: C.source,
      minWidth: "240px",
      render: (f) => <SourceCell field={f} domainId={domainId} />,
    },
  ];
  return (
    <DataTable
      label={STRINGS.table.label}
      columns={columns}
      rows={card.fields}
      getRowId={(f) => f.field_id}
      getRowProps={() => ({ "data-testid": "card-row" })}
    />
  );
}

function ExportButtons({
  domainId,
  kind,
  subject,
}: {
  readonly domainId: string;
  readonly kind: CardKind;
  readonly subject: string;
}): ReactElement {
  const styles = useStyles();
  const exporter = useExportCard();
  const [done, setDone] = useState(false);
  const run = async (format: "json" | "markdown"): Promise<void> => {
    setDone(false);
    try {
      saveBlob(await exporter.mutateAsync({ domainId, kind, subject, format }));
      setDone(true);
    } catch {
      // Shown below from the mutation state.
    }
  };
  return (
    <div>
      <div className={styles.actions}>
        <Button
          data-testid="export-json"
          disabled={exporter.isPending}
          onClick={() => void run("json")}
        >
          {STRINGS.actions.exportJson}
        </Button>
        <Button
          data-testid="export-markdown"
          disabled={exporter.isPending}
          onClick={() => void run("markdown")}
        >
          {STRINGS.actions.exportMarkdown}
        </Button>
      </div>
      <WriteError error={exporter.error} />
      {done ? (
        <p role="status" className={styles.muted} data-testid="export-done">
          {STRINGS.actions.exportDone}
        </p>
      ) : null}
    </div>
  );
}

/** The record routes take a version or a deployment; an agent resolves to its current version. */
function recordTargetOf(card: CardView): string | null {
  const type = card.subject_id.split(":")[3];
  if (type === "agent_version" || type === "model_deployment") return card.subject_id;
  if (type !== "agent") return null;
  const resolved = card.fields.find((f) => f.field_id === "current_version");
  return resolved?.value?.split(" ")[0] ?? null;
}

function CardBody({
  domainId,
  kind,
  subject,
}: {
  readonly domainId: string;
  readonly kind: CardKind;
  readonly subject: string;
}): ReactElement {
  const styles = useStyles();
  const access = useDerivedAccess();
  const query = useCard({ domainId, kind, subject }, domainId !== "" && subject !== "");
  if (query.isError) {
    return (
      <CardProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={4} />
      </div>
    );
  }
  const card = query.data;
  const canRecord = access.permissions.has("catalog.curate");
  const canExport = access.permissions.has("data.export");
  const recordTarget = recordTargetOf(card);
  return (
    <div className={styles.stack}>
      <Panel title={C.fields} landmark="region">
        <p className={styles.note} data-testid="card-disclaimer">
          {card.disclaimer}
        </p>
        <p className={styles.muted}>
          {C.template}: {card.template_version}. {C.hash}: <code>{card.export_sha256}</code>.{" "}
          {C.generated}: {card.generated_at}.
        </p>
        {card.scope_note === null ? null : (
          <p className={styles.muted} data-testid="scope-note">
            {C.scopeNote}
          </p>
        )}
        <FieldsTable card={card} domainId={domainId} />
        {canExport ? <ExportButtons domainId={domainId} kind={kind} subject={subject} /> : null}
      </Panel>
      <Panel title={STRINGS.safety.title} landmark="region">
        <SafetyRecordsTable
          records={card.safety_records}
          truncated={card.safety_truncated}
          canRecord={canRecord}
        />
        {canRecord && recordTarget !== null ? (
          <RecordSafetyDialog domainId={domainId} subject={recordTarget} />
        ) : null}
      </Panel>
    </div>
  );
}

function SubjectForm({
  kind,
  subject,
}: {
  readonly kind: CardKind;
  readonly subject: string;
}): ReactElement {
  const styles = useStyles();
  const [, setParams] = useSearchParams();
  const [draftKind, setDraftKind] = useState<CardKind>(kind);
  const [draftSubject, setDraftSubject] = useState(subject);
  const open = (): void => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set(KIND_PARAM, draftKind);
      next.set(SUBJECT_PARAM, encodeURI(draftSubject.trim()));
      return next;
    });
  };
  return (
    <form
      className={styles.form}
      data-testid="card-subject-form"
      onSubmit={(e) => {
        e.preventDefault();
        open();
      }}
    >
      <Field label={STRINGS.form.kind}>
        <Select value={draftKind} onChange={(_e, d) => setDraftKind(d.value as CardKind)}>
          {CARD_KINDS.map((k) => (
            <option key={k} value={k}>
              {KIND_LABELS[k]}
            </option>
          ))}
        </Select>
      </Field>
      <Field label={STRINGS.form.subject} hint={STRINGS.form.subjectHint}>
        <Input value={draftSubject} onChange={(_e, d) => setDraftSubject(d.value)} />
      </Field>
      <Button appearance="primary" type="submit" disabled={draftSubject.trim() === ""}>
        {STRINGS.form.open}
      </Button>
    </form>
  );
}

/** One agent version, agent or model deployment: recorded facts, their sources, the records. */
export function CardPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  const [params] = useSearchParams();
  const rawKind = params.get(KIND_PARAM);
  const kind: CardKind = isCardKind(rawKind) ? rawKind : "agent-versions";
  const subject = params.get(SUBJECT_PARAM) ?? "";
  let body: ReactElement;
  if (domainId === "") {
    body = (
      <EmptyStateWithNext
        testId="domain-required"
        title={STRINGS.domainRequired}
        nextText={STRINGS.domainNext}
      />
    );
  } else {
    body = (
      <div className={styles.stack}>
        <SubjectForm key={`${kind}|${subject}`} kind={kind} subject={subject} />
        {subject === "" ? (
          <p className={styles.muted} data-testid="subject-required">
            {STRINGS.subjectRequired} {STRINGS.subjectNext}
          </p>
        ) : (
          <CardBody
            key={`${domainId}|${kind}|${subject}`}
            domainId={domainId}
            kind={kind}
            subject={subject}
          />
        )}
      </div>
    );
  }
  return (
    <PageTemplate title={STRINGS.pageTitle} summary={STRINGS.pageSummary} data-testid="cards-page">
      {body}
    </PageTemplate>
  );
}
