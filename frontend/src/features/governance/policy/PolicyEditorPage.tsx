import {
  Button,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  Select,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { useSearchParams } from "react-router";
import { ForbiddenError, type ApiError } from "../../../api/index.js";
import { useSelectedDomain } from "../../../app/domain";
import { EmptyStateWithNext, ErrorState, LoadingState, PageTemplate } from "../../../design-system";
import { NoAccessState, NotEnabledState } from "../shared/states";
import { useCreatePolicy, useGovernanceStatus, usePolicy, useSaveDraft } from "./data";
import {
  KNOWN_RULE_KINDS,
  draftFromView,
  mapPointers,
  newRule,
  pointersOf,
  toBody,
  validateDraft,
  type EditorDraft,
  type KnownRuleDraft,
  type RuleDraft,
  type RuleErrors,
} from "./editorModel";
import { EDITOR_STRINGS as S } from "./editorStrings";
import { GOVPOLICY_DOMAIN_PARAM, GOVPOLICY_POLICIES_ROUTE, GOVPOLICY_POLICY_PARAM } from "./paths";
import { LabelStatusBanner } from "../../admin/labels/LabelSourceBanner";
import { AppliesToForm, formFor } from "./ruleForms";
import { LIMITS, MODES, SEVERITIES, type PolicyFieldsDraft } from "./ruleForms/validation";
import { MODE_LABELS, RULE_KIND_LABELS, SEVERITY_LABELS, SHARED_STRINGS, labelOf } from "./strings";
import type { KnownRuleKind, PolicyView, RuleKindStatusView } from "./types";

const useStyles = makeStyles({
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
    gap: tokens.spacingHorizontalM,
    alignItems: "start",
  },
  card: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
    padding: tokens.spacingHorizontalM,
    border: `1px solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusMedium,
  },
  cardHeader: {
    display: "flex",
    flexWrap: "wrap",
    justifyContent: "space-between",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
  },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  addRow: { display: "flex", alignItems: "end", gap: tokens.spacingHorizontalS, flexWrap: "wrap" },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  error: { color: tokens.colorPaletteRedForeground1, fontSize: tokens.fontSizeBase200 },
  group: { border: "none", margin: 0, padding: 0, minWidth: 0 },
  legend: { fontWeight: tokens.fontWeightSemibold, padding: 0 },
});

function referenceText(error: ApiError): string {
  return error.correlationId !== "" ? ` (${S.reference} ${error.correlationId})` : "";
}

/**
 * The shared client classifies by HTTP status, so a 503 `capability_unavailable` arrives as
 * `dependency_transient`; the problem body's own code is the truth for this state.
 */
function isUnavailable(error: ApiError): boolean {
  return (
    error.code === "capability_unavailable" || error.problem?.code === "capability_unavailable"
  );
}

/** A failed read: 403 forbidden, 503 capability unavailable, 404 absent, anything else generic. */
function LoadError({
  error,
  onRetry,
}: {
  readonly error: ApiError;
  readonly onRetry: () => void;
}): ReactElement {
  if (error instanceof ForbiddenError || error.status === 403) {
    return <NoAccessState what="governance policy" correlationId={error.correlationId} />;
  }
  if (isUnavailable(error)) {
    return (
      <NotEnabledState
        what="Policy editing"
        testId="policy-unavailable"
        detail={`Reason: ${error.problem?.reason ?? SHARED_STRINGS.unknown}.`}
      />
    );
  }
  if (error.status === 404) {
    return (
      <EmptyStateWithNext
        testId="policy-not-found"
        title={S.notFound}
        next={{ label: S.backToList, to: `/${GOVPOLICY_POLICIES_ROUTE}` }}
      />
    );
  }
  return (
    <ErrorState
      testId="policy-load-error"
      title={S.loadFailed}
      message={referenceText(error).trim()}
      onRetry={onRetry}
    />
  );
}

/** What the server said about a refused save. Never retried here; the user decides. */
function Refusal({
  error,
  pointers,
  onReload,
}: {
  readonly error: ApiError;
  readonly pointers: readonly { pointer: string; detail: string }[];
  readonly onReload: () => void;
}): ReactElement {
  const styles = useStyles();
  const reason = error.problem?.reason ?? "";
  const ref = referenceText(error);
  if (error instanceof ForbiddenError || error.status === 403) {
    return (
      <ErrorState
        tone="warning"
        testId="save-forbidden"
        title={S.forbiddenTitle}
        message={`${S.forbiddenSave}${ref}`}
      />
    );
  }
  if (isUnavailable(error)) {
    return (
      <ErrorState
        tone="warning"
        testId="save-unavailable"
        title={S.unavailableTitle}
        message={`${S.unavailableSave} ${S.unavailableMessage} ${reason === "" ? SHARED_STRINGS.unknown : reason}.`}
      />
    );
  }
  if (error.code === "stale_version") {
    const text =
      reason === "policy_published"
        ? S.noOpenDraftPublished
        : reason === "policy_retired"
          ? S.noOpenDraftRetired
          : reason === "policy_draft_exists"
            ? S.draftExists
            : reason === "policy_exists"
              ? S.policyExists
              : S.stale;
    const reloadable = reason !== "policy_draft_exists" && reason !== "policy_exists";
    return (
      <ErrorState
        testId="save-stale"
        title={S.refusedTitle}
        message={`${text}${ref}`}
        action={
          reloadable ? (
            <Button appearance="primary" onClick={onReload}>
              {S.reload}
            </Button>
          ) : undefined
        }
      />
    );
  }
  if (error.code === "invalid_schema") {
    return (
      <div role="alert" data-testid="save-invalid" className={styles.section}>
        <p className={styles.heading}>{S.refusedTitle}</p>
        <p className={styles.muted}>
          {S.refusedReason}: <strong>{reason === "" ? SHARED_STRINGS.unknown : reason}</strong>
          {ref}
        </p>
        {pointers.length === 0 ? null : (
          <ul>
            {pointers.map((p) => (
              <li key={p.pointer}>
                <code>{p.pointer}</code>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }
  return (
    <ErrorState testId="save-failed" title={S.refusedTitle} message={`${S.refusedGeneric}${ref}`} />
  );
}

function RuleCard({
  index,
  total,
  rule,
  errors,
  serverMessages,
  kindStatus,
  readOnly,
  onChange,
  onMove,
  onRemove,
}: {
  readonly index: number;
  readonly total: number;
  readonly rule: RuleDraft;
  readonly errors: RuleErrors | undefined;
  readonly serverMessages: readonly string[];
  readonly kindStatus: RuleKindStatusView | undefined;
  readonly readOnly: boolean;
  readonly onChange: (next: RuleDraft) => void;
  readonly onMove: (by: -1 | 1) => void;
  readonly onRemove: () => void;
}): ReactElement {
  const styles = useStyles();
  const number = index + 1;
  const kindLabel = rule.known
    ? labelOf(RULE_KIND_LABELS, rule.kind)
    : S.unknownKindTitle(rule.kind === "" ? SHARED_STRINGS.unknown : rule.kind);
  const headingId = `${rule.key}-heading`;
  const spec = rule.known ? formFor(rule.kind) : undefined;
  const unavailable = kindStatus?.status === "evaluator_unavailable";
  const patch = (next: Partial<KnownRuleDraft>): void => {
    if (rule.known) onChange({ ...rule, ...next });
  };
  return (
    <section
      className={styles.card}
      aria-labelledby={headingId}
      data-testid="rule-card"
      data-kind={rule.kind}
    >
      <div className={styles.cardHeader}>
        <h3 id={headingId} className={styles.heading}>
          {S.ruleHeading(number, rule.rule_id, kindLabel)}
        </h3>
        <div className={styles.actions}>
          <Button disabled={readOnly || index === 0} onClick={() => onMove(-1)}>
            {S.moveUp(number)}
          </Button>
          <Button disabled={readOnly || index === total - 1} onClick={() => onMove(1)}>
            {S.moveDown(number)}
          </Button>
          <Button disabled={readOnly} onClick={onRemove}>
            {S.removeRule(number)}
          </Button>
        </div>
      </div>
      {unavailable ? (
        <MessageBar intent="warning" data-testid="kind-unavailable">
          <MessageBarBody>
            {S.unavailableKind}
            {kindStatus?.reason ? S.unavailableKindReason(kindStatus.reason) : ""}
          </MessageBarBody>
        </MessageBar>
      ) : null}
      {serverMessages.map((message) => (
        <span key={message} role="alert" className={styles.error} data-testid="rule-server-error">
          {message}
        </span>
      ))}
      {!rule.known || spec === undefined ? (
        <div data-testid="unknown-rule">
          <p className={styles.muted}>
            <strong>{rule.kind === "" ? SHARED_STRINGS.unknown : rule.kind}</strong>:{" "}
            {SHARED_STRINGS.noEditor}.
          </p>
          <p className={styles.muted}>{S.unknownKindBody}</p>
        </div>
      ) : (
        <>
          {rule.kind === "data_sensitivity_access" ? <LabelStatusBanner /> : null}
          <div className={styles.grid}>
            <Field
              label={S.ruleId}
              required
              hint={S.ruleIdHint}
              validationState={errors?.header["rule_id"] === undefined ? "none" : "error"}
              validationMessage={errors?.header["rule_id"]}
            >
              <Input
                value={rule.rule_id}
                disabled={readOnly}
                onChange={(_e, d) => patch({ rule_id: d.value })}
              />
            </Field>
            <Field
              label={S.ruleSeverity}
              validationState={errors?.header["severity"] === undefined ? "none" : "error"}
              validationMessage={errors?.header["severity"]}
            >
              <Select
                value={rule.severity}
                disabled={readOnly}
                onChange={(_e, d) => patch({ severity: d.value })}
              >
                <option value="">{S.ruleSeverityInherit}</option>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {labelOf(SEVERITY_LABELS, s)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <spec.Form
            value={rule.params}
            idPrefix={rule.key}
            errors={errors?.params ?? {}}
            disabled={readOnly}
            onChange={(params) => patch({ params })}
          />
          <fieldset className={styles.group}>
            <legend className={styles.legend}>{S.appliesTo}</legend>
            <p className={styles.muted}>{S.appliesToHint}</p>
            <AppliesToForm
              value={rule.applies}
              idPrefix={`${rule.key}-applies`}
              errors={errors?.applies ?? {}}
              disabled={readOnly}
              onChange={(applies) => patch({ applies })}
            />
          </fieldset>
        </>
      )}
    </section>
  );
}

function EditorBody({
  view,
  policyId,
  domainId,
  kindStatuses,
  onSaved,
  onReload,
}: {
  readonly view: PolicyView | undefined;
  readonly policyId: string;
  readonly domainId: string;
  readonly kindStatuses: ReadonlyMap<string, RuleKindStatusView>;
  readonly onSaved: (message: string, createdId: string | undefined) => void;
  readonly onReload: () => void;
}): ReactElement {
  const styles = useStyles();
  const isNew = view === undefined;
  const readOnly = view !== undefined && view.policy.status !== "draft";
  const [draft, setDraft] = useState<EditorDraft>(() => draftFromView(view, policyId));
  const [attempted, setAttempted] = useState(false);
  const [refusal, setRefusal] = useState<ApiError | undefined>(undefined);
  const [addKind, setAddKind] = useState<KnownRuleKind>(KNOWN_RULE_KINDS[0] as KnownRuleKind);
  const create = useCreatePolicy();
  const save = useSaveDraft();
  const pending = create.isPending || save.isPending;
  const errors = validateDraft(draft, isNew);
  const show = attempted;
  const fieldError = (name: string): string | undefined => (show ? errors.fields[name] : undefined);

  const pointers = refusal === undefined ? [] : pointersOf(refusal);
  const mapped = mapPointers(pointers, refusal?.problem?.reason ?? "invalid_schema");

  const setFields = (patch: Partial<PolicyFieldsDraft>): void =>
    setDraft({ ...draft, fields: { ...draft.fields, ...patch } });
  const setRules = (rules: readonly RuleDraft[]): void => setDraft({ ...draft, rules });

  const submit = (): void => {
    setAttempted(true);
    if (!errors.ok || readOnly) return;
    setRefusal(undefined);
    const body = toBody(draft);
    const onError = (error: ApiError): void => setRefusal(error);
    // mutateAsync, not mutate(vars, {onSuccess}): a successful save invalidates the policy query,
    // the refetch brings a new ETag and that remounts this body (its key carries the ETag).
    // TanStack drops per-call mutate callbacks of an unmounted caller, so the "saved" notice was
    // lost whenever the refetch won the race. The promise resolves regardless, and onSaved sets
    // state on the parent page, which stays mounted.
    if (view === undefined) {
      const id = draft.fields.policy_id.trim();
      void create
        .mutateAsync({ domainId, body: { policy_id: id, ...body } })
        .then(() => onSaved(S.created, id), onError);
    } else {
      void save
        .mutateAsync({ domainId, policyId: view.policy.policy_id, body, etag: view.etag })
        .then(() => onSaved(S.saved, undefined), onError);
    }
  };

  const move = (index: number, by: -1 | 1): void => {
    const next = [...draft.rules];
    const [item] = next.splice(index, 1);
    if (item === undefined) return;
    next.splice(index + by, 0, item);
    setRules(next);
  };

  const atMax = draft.rules.length >= LIMITS.ruleCount.max;

  return (
    <form
      className={styles.section}
      aria-label={isNew ? S.titleNew : S.titleEdit}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      {readOnly ? (
        <MessageBar intent="info" data-testid="not-draft">
          <MessageBarBody>{S.notDraft}</MessageBarBody>
        </MessageBar>
      ) : null}
      {view !== undefined && view.publish_refusals.length > 0 ? (
        <div data-testid="publish-refusals">
          <p className={styles.heading}>{S.publishRefusals}</p>
          <ul>
            {view.publish_refusals.map((r) => (
              <li key={`${r.reason}${r.pointer}`}>
                {r.reason}: <code>{r.pointer}</code>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <h2 className={styles.heading}>{S.sectionPolicy}</h2>
      <div className={styles.grid}>
        <Field
          label={S.policyId}
          required
          hint={isNew ? S.policyIdHint : S.policyIdLocked}
          validationState={fieldError("policy_id") === undefined ? "none" : "error"}
          validationMessage={fieldError("policy_id")}
        >
          <Input
            value={draft.fields.policy_id}
            disabled={!isNew}
            onChange={(_e, d) => setFields({ policy_id: d.value })}
          />
        </Field>
        <Field
          label={S.displayName}
          required
          hint={S.displayNameHint}
          validationState={
            (fieldError("display_name") ?? mapped.fields["display_name"]) === undefined
              ? "none"
              : "error"
          }
          validationMessage={fieldError("display_name") ?? mapped.fields["display_name"]}
        >
          <Input
            value={draft.fields.display_name}
            disabled={readOnly}
            onChange={(_e, d) => setFields({ display_name: d.value })}
          />
        </Field>
        <Field
          label={S.documentUrl}
          hint={S.documentUrlHint}
          validationState={
            (fieldError("document_url") ?? mapped.fields["document_url"]) === undefined
              ? "none"
              : "error"
          }
          validationMessage={fieldError("document_url") ?? mapped.fields["document_url"]}
        >
          <Input
            value={draft.fields.document_url}
            disabled={readOnly}
            onChange={(_e, d) => setFields({ document_url: d.value })}
          />
        </Field>
        <Field
          label={S.severity}
          validationState={fieldError("severity") === undefined ? "none" : "error"}
          validationMessage={fieldError("severity")}
        >
          <Select
            value={draft.fields.severity}
            disabled={readOnly}
            onChange={(_e, d) => setFields({ severity: d.value })}
          >
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {labelOf(SEVERITY_LABELS, s)}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label={S.mode}
          hint={S.modeHint}
          validationState={draft.fields.mode === "enforce" ? "warning" : "none"}
          validationMessage={draft.fields.mode === "enforce" ? S.modeEnforceHint : undefined}
        >
          <Select
            value={draft.fields.mode}
            disabled={readOnly}
            onChange={(_e, d) => setFields({ mode: d.value })}
          >
            {MODES.map((m) => (
              <option key={m} value={m}>
                {labelOf(MODE_LABELS, m)}
              </option>
            ))}
          </Select>
        </Field>
      </div>

      <h2 className={styles.heading}>{S.sectionRules}</h2>
      <p className={styles.muted}>{S.ruleCount(draft.rules.length, LIMITS.ruleCount.max)}</p>
      {show && errors.rulesTotal !== undefined ? (
        <span role="alert" className={styles.error}>
          {S.noRules}
        </span>
      ) : null}
      {draft.rules.map((rule, index) => (
        <RuleCard
          key={rule.key}
          index={index}
          total={draft.rules.length}
          rule={rule}
          errors={show ? errors.rules[index] : undefined}
          serverMessages={mapped.rules[index] ?? []}
          kindStatus={kindStatuses.get(rule.kind)}
          readOnly={readOnly}
          onChange={(next) => setRules(draft.rules.map((r, i) => (i === index ? next : r)))}
          onMove={(by) => move(index, by)}
          onRemove={() => setRules(draft.rules.filter((_r, i) => i !== index))}
        />
      ))}
      <div className={styles.addRow}>
        <Field label={S.addRuleKind}>
          <Select
            value={addKind}
            disabled={readOnly}
            onChange={(_e, d) => setAddKind(d.value as KnownRuleKind)}
          >
            {KNOWN_RULE_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {labelOf(RULE_KIND_LABELS, kind)}
              </option>
            ))}
          </Select>
        </Field>
        <Button
          disabled={readOnly || atMax}
          onClick={() =>
            setRules([
              ...draft.rules,
              newRule(
                addKind,
                draft.rules.map((r) => r.rule_id),
              ),
            ])
          }
        >
          {S.addRule}
        </Button>
        {atMax ? <span className={styles.muted}>{S.addRuleAtMax}</span> : null}
      </div>

      {show && !errors.ok ? (
        <span role="alert" className={styles.error} data-testid="fix-errors">
          {S.fixErrors}
        </span>
      ) : null}
      {refusal === undefined ? null : (
        <Refusal error={refusal} pointers={pointers} onReload={onReload} />
      )}
      <div className={styles.actions}>
        <Button appearance="primary" type="submit" disabled={pending || readOnly}>
          {pending ? S.saving : isNew ? S.create : S.save}
        </Button>
      </div>
    </form>
  );
}

/**
 * The typed policy draft editor (PRP-106 item 3). `?domain_id=&policy_id=`; no policy id means a
 * new policy. Saves go through the server only: a new policy is `POST .../policies`, an existing
 * draft is `PUT .../draft` with the loaded ETag as `If-Match`, and a 409 is shown, never retried.
 * Every parameter is a typed input; no form has an expression, rule-text or code field.
 */
export function PolicyEditorPage(): ReactElement {
  const [params, setParams] = useSearchParams();
  const { domainId } = useSelectedDomain();
  const policyId = params.get(GOVPOLICY_POLICY_PARAM)?.trim() ?? "";
  const isNew = policyId === "";
  const policyQuery = usePolicy({ domainId, policyId }, !isNew && domainId !== "");
  const status = useGovernanceStatus({});
  const [notice, setNotice] = useState<string | undefined>(undefined);
  const [reloads, setReloads] = useState(0);

  const kindStatuses = new Map<string, RuleKindStatusView>(
    (status.data?.rule_kinds ?? []).map((k) => [k.kind, k]),
  );

  const onSaved = (message: string, createdId: string | undefined): void => {
    setNotice(message);
    if (createdId !== undefined) {
      const next = new URLSearchParams(params);
      next.set(GOVPOLICY_POLICY_PARAM, createdId);
      if (domainId !== "") next.set(GOVPOLICY_DOMAIN_PARAM, domainId);
      setParams(next, { replace: true });
    }
  };
  const onReload = (): void => {
    setNotice(undefined);
    setReloads((n) => n + 1);
    void policyQuery.refetch();
  };

  const title = isNew ? S.titleNew : S.titleEdit;
  let content: ReactElement;
  if (domainId === "") {
    content = (
      <EmptyStateWithNext testId="no-domain" title={S.noDomain} nextText={S.noDomainNext} />
    );
  } else if (isNew) {
    content = (
      <EditorBody
        key={`new-${reloads}`}
        view={undefined}
        policyId=""
        domainId={domainId}
        kindStatuses={kindStatuses}
        onSaved={onSaved}
        onReload={onReload}
      />
    );
  } else if (policyQuery.error !== null) {
    content = <LoadError error={policyQuery.error} onRetry={() => void policyQuery.refetch()} />;
  } else if (policyQuery.data === undefined) {
    content = <LoadingState label={S.loading} rows={5} />;
  } else {
    content = (
      <EditorBody
        key={`${policyQuery.data.policy.policy_id}:${policyQuery.data.etag}:${reloads}`}
        view={policyQuery.data}
        policyId={policyId}
        domainId={domainId}
        kindStatuses={kindStatuses}
        onSaved={onSaved}
        onReload={onReload}
      />
    );
  }

  return (
    <PageTemplate title={title} summary={S.description} help={S.help} data-testid="policy-editor">
      {notice === undefined ? null : (
        <MessageBar intent="success" data-testid="save-notice">
          <MessageBarBody>{notice}</MessageBarBody>
        </MessageBar>
      )}
      {content}
    </PageTemplate>
  );
}
