import {
  Button,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  DialogTrigger,
  Field,
  Input,
  Select,
  Textarea,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { useRecordFromEvaluation, useRecordSafety } from "./data";
import { WriteError } from "./parts";
import { METHOD_LABELS, STRINGS } from "./strings";
import type { FindingCounts, Method, RecordBody } from "./types";

const R = STRINGS.record;
const METHODS = Object.keys(METHOD_LABELS) as Method[];
const LEVELS: readonly (keyof FindingCounts)[] = ["critical", "high", "medium", "low", "info"];
const TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?Z$/;
const SHA256 = /^[a-f0-9]{64}$/;
const COUNT = /^\d{1,7}$/;

const useStyles = makeStyles({
  form: { display: "grid", rowGap: tokens.spacingVerticalM, gridTemplateColumns: "minmax(0, 1fr)" },
  counts: {
    display: "grid",
    columnGap: tokens.spacingHorizontalS,
    gridTemplateColumns: "repeat(5, minmax(0, 1fr))",
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

type PassChoice = "none" | "true" | "false";

function split(value: string, separator: RegExp): string[] {
  return value
    .split(separator)
    .map((v) => v.trim())
    .filter((v) => v !== "");
}

function newKey(): string {
  return `key-${crypto.randomUUID()}`;
}

/** Steward action: record a run made with the customer's own tooling, or derive one. */
export function RecordSafetyDialog({
  domainId,
  subject,
}: {
  readonly domainId: string;
  readonly subject: string;
}): ReactElement {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={(_e, d) => setOpen(d.open)}>
      <DialogTrigger disableButtonEnhancement>
        <Button appearance="primary" data-testid="record-open">
          {R.open}
        </Button>
      </DialogTrigger>
      <DialogSurface data-testid="record-dialog">
        {open ? (
          <DialogForm domainId={domainId} subject={subject} onClose={() => setOpen(false)} />
        ) : null}
      </DialogSurface>
    </Dialog>
  );
}

function DialogForm({
  domainId,
  subject,
  onClose,
}: {
  readonly domainId: string;
  readonly subject: string;
  readonly onClose: () => void;
}): ReactElement {
  const styles = useStyles();
  const record = useRecordSafety();
  const derive = useRecordFromEvaluation();
  const [key] = useState(newKey);
  const [method, setMethod] = useState<Method>("red_team_automated");
  const [performedAt, setPerformedAt] = useState("");
  const [tool, setTool] = useState("");
  const [categories, setCategories] = useState("");
  const [counts, setCounts] = useState<Record<string, string>>({});
  const [passed, setPassed] = useState<PassChoice>("none");
  const [evidence, setEvidence] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [datasetVersion, setDatasetVersion] = useState("");
  const [artifact, setArtifact] = useState("");
  const [evaluationId, setEvaluationId] = useState("");
  const [done, setDone] = useState<string | null>(null);

  const dataset = datasetId.trim() !== "" || datasetVersion.trim() !== "";
  const valid =
    TIMESTAMP.test(performedAt.trim()) &&
    (!dataset || (datasetId.trim() !== "" && datasetVersion.trim() !== "")) &&
    (artifact.trim() === "" || SHA256.test(artifact.trim())) &&
    LEVELS.every((l) => (counts[l] ?? "") === "" || COUNT.test(counts[l] ?? ""));

  const submit = async (): Promise<void> => {
    const findings: Partial<Record<keyof FindingCounts, number>> = {};
    for (const level of LEVELS) {
      const raw = counts[level] ?? "";
      if (raw !== "") findings[level] = Number(raw);
    }
    const body: RecordBody = {
      idempotency_key: key,
      method,
      performed_at: performedAt.trim(),
      attack_categories: split(categories, /,/),
      tool_ref: tool.trim() === "" ? null : tool.trim(),
      findings,
      passed: passed === "none" ? null : passed === "true",
      evidence_refs: split(evidence, /\r?\n/),
      dataset: dataset
        ? { dataset_id: datasetId.trim(), dataset_version: datasetVersion.trim() }
        : null,
      imported_artifact_sha256: artifact.trim() === "" ? null : artifact.trim(),
    };
    try {
      await record.mutateAsync({ domainId, subject, body });
      setDone(R.done);
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };

  const fromEvaluation = async (): Promise<void> => {
    try {
      await derive.mutateAsync({ domainId, subject, evaluationId: evaluationId.trim() });
      setDone(R.done);
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };

  return (
    <DialogBody>
      <DialogTitle>{R.title}</DialogTitle>
      <DialogContent>
        <div className={styles.form}>
          <p className={styles.muted}>{R.intro}</p>
          <Field label={R.method} required>
            <Select value={method} onChange={(_e, d) => setMethod(d.value as Method)}>
              {METHODS.map((m) => (
                <option key={m} value={m}>
                  {METHOD_LABELS[m]}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={R.performedAt} hint={R.performedAtHint} required>
            <Input value={performedAt} onChange={(_e, d) => setPerformedAt(d.value)} />
          </Field>
          <Field label={R.tool} hint={R.toolHint}>
            <Input value={tool} onChange={(_e, d) => setTool(d.value)} />
          </Field>
          <Field label={R.categories} hint={R.categoriesHint}>
            <Input value={categories} onChange={(_e, d) => setCategories(d.value)} />
          </Field>
          <Field label={R.counts} hint={R.countsHint}>
            <div className={styles.counts}>
              {LEVELS.map((level) => (
                <Input
                  key={level}
                  aria-label={R[level]}
                  placeholder={R[level]}
                  inputMode="numeric"
                  value={counts[level] ?? ""}
                  onChange={(_e, d) => setCounts({ ...counts, [level]: d.value })}
                />
              ))}
            </div>
          </Field>
          <Field label={R.passed}>
            <Select value={passed} onChange={(_e, d) => setPassed(d.value as PassChoice)}>
              <option value="none">{R.passedNone}</option>
              <option value="true">{R.passedTrue}</option>
              <option value="false">{R.passedFalse}</option>
            </Select>
          </Field>
          <Field label={R.evidence} hint={R.evidenceHint}>
            <Textarea
              value={evidence}
              onChange={(_e, d) => setEvidence(d.value)}
              resize="vertical"
            />
          </Field>
          <Field label={R.datasetId}>
            <Input value={datasetId} onChange={(_e, d) => setDatasetId(d.value)} />
          </Field>
          <Field label={R.datasetVersion}>
            <Input value={datasetVersion} onChange={(_e, d) => setDatasetVersion(d.value)} />
          </Field>
          <Field label={R.artifactHash} hint={R.artifactHint}>
            <Input value={artifact} onChange={(_e, d) => setArtifact(d.value)} />
          </Field>
          <WriteError error={record.error} />
          <Field label={R.fromEvaluation} hint={R.fromEvaluationHint}>
            <Input
              aria-label={R.evaluationId}
              placeholder={R.evaluationId}
              value={evaluationId}
              onChange={(_e, d) => setEvaluationId(d.value)}
            />
          </Field>
          <WriteError error={derive.error} />
          {done === null ? null : (
            <p role="status" data-testid="record-done" className={styles.muted}>
              {done}
            </p>
          )}
        </div>
      </DialogContent>
      <DialogActions>
        <Button
          appearance="primary"
          data-testid="record-submit"
          disabled={!valid || record.isPending}
          onClick={() => void submit()}
        >
          {record.isPending ? R.saving : R.submit}
        </Button>
        <Button
          data-testid="record-from-evaluation"
          disabled={evaluationId.trim() === "" || derive.isPending}
          onClick={() => void fromEvaluation()}
        >
          {R.fromSubmit}
        </Button>
        <Button appearance="secondary" onClick={onClose}>
          {R.cancel}
        </Button>
      </DialogActions>
    </DialogBody>
  );
}
