import {
  Button,
  Field,
  Input,
  Select,
  Textarea,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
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
  StatusPill,
  type DataTableColumn,
} from "../../design-system";
import {
  useAssessments,
  useCreateAssessment,
  useDeterminations,
  useQuestionnaire,
  useRecordDetermination,
  useSaveAssessmentDraft,
  useSubmitAssessment,
  useSystem,
  useSystemAction,
} from "./data";
import { Person, RecordedTier, RiskProblem, WriteError } from "./parts";
import { RISK_ROUTE, RISK_SYSTEM_PARAM } from "./paths";
import { stateTone } from "./RiskRegisterPage";
import {
  ANSWER_LABELS,
  ASSESSMENT_STATUS_LABELS,
  STATE_LABELS,
  STRINGS,
  TIER_LABELS,
  labelOf,
  recordedText,
} from "./strings";
import type {
  Answer,
  AssessmentView,
  DeterminationView,
  QuestionView,
  SystemDetailView,
} from "./types";

const S = STRINGS.system;
const Q = STRINGS.questionnaire;
const A = STRINGS.assessments;
const ANSWERS: readonly Answer[] = ["yes", "no", "unknown", "not_applicable"];

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  row: { display: "flex", flexWrap: "wrap", columnGap: tokens.spacingHorizontalS },
  form: { display: "grid", rowGap: tokens.spacingVerticalM, maxWidth: "720px" },
  dl: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
  },
  dd: { margin: 0, overflowWrap: "anywhere" },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  list: { margin: 0, paddingInlineStart: tokens.spacingHorizontalL },
});

interface Ids {
  readonly domainId: string;
  readonly systemId: string;
}

function Details({
  system,
  canManage,
}: {
  readonly system: SystemDetailView;
  readonly canManage: boolean;
}): ReactElement {
  const styles = useStyles();
  const register = useSystemAction("register");
  const retire = useSystemAction("retire");
  const ids = { domainId: system.domain_id, systemId: system.ai_system_id, etag: system.etag };
  return (
    <Panel title={S.detailsTitle} landmark="region">
      <dl className={styles.dl}>
        <dt>{S.idLabel}</dt>
        <dd className={styles.dd}>{system.ai_system_id}</dd>
        <dt>{S.stateLabel}</dt>
        <dd className={styles.dd}>
          <StatusPill label={labelOf(STATE_LABELS, system.state)} tone={stateTone(system.state)} />
        </dd>
        <dt>{S.membersLabel}</dt>
        <dd className={styles.dd}>
          <ul className={styles.list} data-testid="members">
            {system.member_ids.map((m) => (
              <li key={m}>
                <span data-slot="entity-id">{m}</span>
              </li>
            ))}
          </ul>
        </dd>
        <dt>{S.ownersLabel}</dt>
        <dd className={styles.dd}>
          {system.owner_ids.length === 0
            ? S.noOwners
            : system.owner_ids.map((o) => <Person key={o} id={o} />)}
        </dd>
        <dt>{S.intendedUseLabel}</dt>
        <dd className={styles.dd}>{system.intended_use}</dd>
      </dl>
      {canManage && system.state !== "retired" ? (
        <div className={styles.stack}>
          <div className={styles.row}>
            {system.state === "draft" ? (
              <Button
                appearance="primary"
                disabled={register.isPending}
                onClick={() => void register.mutateAsync(ids).catch(() => undefined)}
              >
                {S.register}
              </Button>
            ) : null}
            <Button
              disabled={retire.isPending}
              onClick={() => void retire.mutateAsync(ids).catch(() => undefined)}
            >
              {S.retire}
            </Button>
          </div>
          <p className={styles.muted}>{S.retireHint}</p>
          <WriteError error={register.error ?? retire.error} />
        </div>
      ) : null}
    </Panel>
  );
}

function History({ ids }: { readonly ids: Ids }): ReactElement {
  const query = useDeterminations(ids);
  if (query.isError) return <RiskProblem error={query.error} title={STRINGS.loadFailed} />;
  if (query.isPending) return <LoadingState label={STRINGS.loading} rows={2} />;
  if (query.data.items.length === 0) return <p>{S.historyEmpty}</p>;
  const columns: readonly DataTableColumn<DeterminationView>[] = [
    {
      key: "recorded",
      header: S.columns.recorded,
      render: (d) => recordedText(d.tier, d.determined_by, d.determined_at),
    },
    { key: "framework", header: S.columns.framework, render: (d) => d.framework },
    { key: "answers", header: S.columns.answers, render: (d) => String(d.answers.length) },
  ];
  return (
    <DataTable
      label={S.historyLabel}
      columns={columns}
      rows={query.data.items}
      getRowId={(d) => d.determination_id}
    />
  );
}

function QuestionRow({
  question,
  value,
  onChange,
}: {
  readonly question: QuestionView;
  readonly value: Answer | "";
  readonly onChange: (value: Answer) => void;
}): ReactElement {
  return (
    <Field label={question.text} required={question.required}>
      <Select
        value={value}
        data-testid={`answer-${question.question_id}`}
        onChange={(_e, d) => onChange(d.value as Answer)}
      >
        <option value="" disabled>
          {STRINGS.choose}
        </option>
        {ANSWERS.map((a) => (
          <option key={a} value={a}>
            {labelOf(ANSWER_LABELS, a)}
          </option>
        ))}
      </Select>
    </Field>
  );
}

function DeterminationForm({ system }: { readonly system: SystemDetailView }): ReactElement {
  const styles = useStyles();
  const questionnaire = useQuestionnaire({ templateId: "ai-use-v1" });
  const record = useRecordDetermination();
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [tier, setTier] = useState("");
  const [saved, setSaved] = useState(false);
  if (questionnaire.isError) {
    return <RiskProblem error={questionnaire.error} title={STRINGS.loadFailed} />;
  }
  if (questionnaire.isPending) return <LoadingState label={Q.loading} rows={3} />;
  const q = questionnaire.data;
  const missing = q.questions.some((x) => x.required && answers[x.question_id] === undefined);
  const submit = async (): Promise<void> => {
    setSaved(false);
    try {
      await record.mutateAsync({
        domainId: system.domain_id,
        systemId: system.ai_system_id,
        etag: system.etag,
        body: {
          tier,
          questionnaire_id: q.template_id,
          questionnaire_version: q.version,
          answers: Object.entries(answers).map(([question_id, answer]) => ({
            question_id,
            answer,
          })),
        },
      });
      setSaved(true);
    } catch {
      // Shown by WriteError.
    }
  };
  return (
    <Panel title={Q.title} landmark="region">
      <form
        className={styles.form}
        data-testid="determination-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <p className={styles.muted}>{Q.intro}</p>
        {q.questions.map((question) => (
          <QuestionRow
            key={question.question_id}
            question={question}
            value={answers[question.question_id] ?? ""}
            onChange={(v) => setAnswers((prev) => ({ ...prev, [question.question_id]: v }))}
          />
        ))}
        <Field label={Q.tier} required>
          <Select value={tier} data-testid="tier-select" onChange={(_e, d) => setTier(d.value)}>
            <option value="" disabled>
              {STRINGS.choose}
            </option>
            {q.tiers.map((t) => (
              <option key={t} value={t}>
                {labelOf(TIER_LABELS, t)}
              </option>
            ))}
          </Select>
        </Field>
        <WriteError error={record.error} />
        {saved ? <p className={styles.muted}>{Q.saved}</p> : null}
        <div>
          <Button
            appearance="primary"
            type="submit"
            disabled={missing || tier === "" || record.isPending}
          >
            {Q.submit}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function controlList(text: string): string[] {
  return text
    .split(",")
    .map((c) => c.trim())
    .filter((c) => c !== "");
}

function AssessmentEditor({
  ids,
  assessment,
  canManage,
}: {
  readonly ids: Ids;
  readonly assessment: AssessmentView;
  readonly canManage: boolean;
}): ReactElement {
  const styles = useStyles();
  const save = useSaveAssessmentDraft();
  const submit = useSubmitAssessment();
  const [narratives, setNarratives] = useState<Record<string, string>>(() =>
    Object.fromEntries(assessment.sections.map((s) => [s.section_id, s.narrative])),
  );
  const [controls, setControls] = useState<Record<string, string>>(() =>
    Object.fromEntries(assessment.sections.map((s) => [s.section_id, s.control_ids.join(", ")])),
  );
  const [notice, setNotice] = useState("");
  const sealed = assessment.status !== "draft";
  const editable = canManage && !sealed;
  const next = canManage && (assessment.status === "approved" || assessment.status === "rejected");
  const sections = assessment.sections.map((s) => ({
    section_id: s.section_id,
    narrative: narratives[s.section_id] ?? "",
    control_ids: controlList(controls[s.section_id] ?? ""),
  }));
  const version = {
    ...ids,
    assessmentId: assessment.assessment_id,
    version: assessment.version,
    etag: assessment.etag,
  };
  return (
    <div className={styles.stack} data-testid={`assessment-${assessment.version}`}>
      <div className={styles.row}>
        <strong>{A.versionLabel(assessment.version)}</strong>
        <StatusPill
          label={labelOf(ASSESSMENT_STATUS_LABELS, assessment.status)}
          tone={assessment.status === "approved" ? "success" : "neutral"}
        />
        <span className={styles.muted}>{A.authoredBy(assessment.authored_by)}</span>
        {assessment.decided_by === null ? null : (
          <span className={styles.muted} data-testid="decided-by">
            {A.decidedBy(assessment.decided_by, assessment.approved_at)}
          </span>
        )}
      </div>
      {assessment.review_reason === null ? null : (
        <p data-testid="review-reason">
          {A.reviewReason}: {assessment.review_reason}
        </p>
      )}
      {assessment.sections.map((s) => (
        <div key={s.section_id} className={styles.form}>
          <Field label={A.narrative(s.title)}>
            <Textarea
              value={narratives[s.section_id] ?? ""}
              readOnly={!editable}
              resize="vertical"
              onChange={(_e, d) => setNarratives((p) => ({ ...p, [s.section_id]: d.value }))}
            />
          </Field>
          <Field label={A.controls}>
            <Input
              value={controls[s.section_id] ?? ""}
              readOnly={!editable}
              onChange={(_e, d) => setControls((p) => ({ ...p, [s.section_id]: d.value }))}
            />
          </Field>
        </div>
      ))}
      {sealed ? <p className={styles.muted}>{A.sealedHint}</p> : null}
      <WriteError error={save.error ?? submit.error} />
      {notice === "" ? null : <p className={styles.muted}>{notice}</p>}
      <div className={styles.row}>
        {editable ? (
          <>
            <Button
              disabled={save.isPending}
              onClick={() =>
                void save
                  .mutateAsync({ ...version, sections })
                  .then(() => setNotice(A.saved))
                  .catch(() => undefined)
              }
            >
              {A.save}
            </Button>
            <Button
              appearance="primary"
              disabled={submit.isPending}
              onClick={() =>
                void submit
                  .mutateAsync(version)
                  .then(() => setNotice(A.submitted))
                  .catch(() => undefined)
              }
            >
              {A.submit}
            </Button>
          </>
        ) : null}
        {next ? (
          <Button
            disabled={save.isPending}
            onClick={() =>
              void save
                .mutateAsync({ ...version, version: assessment.version + 1, sections })
                .catch(() => undefined)
            }
          >
            {A.newVersion}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function Assessments({
  ids,
  canManage,
}: {
  readonly ids: Ids;
  readonly canManage: boolean;
}): ReactElement {
  const styles = useStyles();
  const query = useAssessments(ids);
  const create = useCreateAssessment();
  if (query.isError) return <RiskProblem error={query.error} title={STRINGS.loadFailed} />;
  if (query.isPending) return <LoadingState label={STRINGS.loading} rows={2} />;
  // Newest version of each assessment first; earlier versions stay readable below it.
  const items = query.data.items;
  return (
    <Panel title={A.title} landmark="region">
      <div className={styles.stack}>
        {items.length === 0 ? <p>{A.empty}</p> : null}
        {items.map((a) => (
          <AssessmentEditor
            key={`${a.assessment_id}-${a.version}-${a.etag}`}
            ids={ids}
            assessment={a}
            canManage={canManage && a === items.find((x) => x.assessment_id === a.assessment_id)}
          />
        ))}
        {canManage && items.length === 0 ? (
          <div>
            <Button
              appearance="primary"
              disabled={create.isPending}
              onClick={() =>
                void create.mutateAsync({ ...ids, sections: [] }).catch(() => undefined)
              }
            >
              {A.start}
            </Button>
          </div>
        ) : null}
        <WriteError error={create.error} />
      </div>
    </Panel>
  );
}

/** One AI system: members, the recorded tier with who and when, determinations, assessments. */
export function RiskSystemPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  const [params] = useSearchParams();
  const systemId = params.get(RISK_SYSTEM_PARAM) ?? "";
  const access = useDerivedAccess();
  const canManage = access.permissions.has("risk.manage");
  const ids = { domainId, systemId };
  const query = useSystem(ids, domainId !== "" && systemId !== "");
  const back = (
    <Link to={`/${RISK_ROUTE}?domain_id=${encodeURIComponent(domainId)}`}>{S.back}</Link>
  );
  let body: ReactElement;
  if (domainId === "" || systemId === "") {
    body = <EmptyStateWithNext title={S.missing} nextText={STRINGS.domainNext} />;
  } else if (query.isError) {
    body = <RiskProblem error={query.error} title={S.missing} />;
  } else if (query.isPending) {
    body = <LoadingState label={STRINGS.loading} rows={4} />;
  } else {
    const system = query.data;
    body = (
      <div className={styles.stack}>
        <Details system={system} canManage={canManage} />
        <Panel title={S.tierTitle} landmark="region">
          <RecordedTier determination={system.current_determination} />
          <h3>{S.historyTitle}</h3>
          <History ids={ids} />
        </Panel>
        {canManage && system.state !== "retired" ? (
          <DeterminationForm key={system.etag} system={system} />
        ) : null}
        <Assessments ids={ids} canManage={canManage && system.state !== "retired"} />
      </div>
    );
  }
  return (
    <PageTemplate
      title={query.data?.display_name ?? STRINGS.pageTitle}
      summary={S.summary}
      actions={back}
      data-testid="risk-system-page"
    >
      {body}
    </PageTemplate>
  );
}
