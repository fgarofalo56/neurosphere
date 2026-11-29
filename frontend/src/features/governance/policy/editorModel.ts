import type { ApiError } from "../../../api/index.js";
import { VALIDATION_STRINGS as V } from "./editorStrings";
import { formFor } from "./ruleForms";
import {
  LIMITS,
  appliesToFrom,
  appliesToParams,
  emptyAppliesTo,
  validateAppliesTo,
  validatePolicyFields,
  validateRuleHeader,
  type AppliesToDraft,
  type Errors,
  type ParamsDraft,
  type PolicyFieldsDraft,
} from "./ruleForms/validation";
import {
  KNOWN_RULE_KINDS,
  isKnownRuleKind,
  type EnforcementMode,
  type KnownRuleKind,
  type PolicyDraftBody,
  type PolicyRule,
  type PolicySeverity,
  type PolicyView,
} from "./types";

/**
 * The editor's working copy of a policy and its conversion to and from the wire documents.
 * Rules of a kind this console has no form for are carried verbatim (`raw`) and sent unchanged.
 */
export interface KnownRuleDraft {
  readonly known: true;
  readonly key: string;
  readonly kind: KnownRuleKind;
  readonly rule_id: string;
  readonly severity: string;
  readonly applies: AppliesToDraft;
  readonly params: ParamsDraft;
}

export interface UnknownRuleDraft {
  readonly known: false;
  readonly key: string;
  readonly kind: string;
  readonly rule_id: string;
  readonly raw: unknown;
}

export type RuleDraft = KnownRuleDraft | UnknownRuleDraft;

export interface EditorDraft {
  readonly fields: PolicyFieldsDraft;
  readonly rules: readonly RuleDraft[];
}

let counter = 0;
export function nextKey(): string {
  counter += 1;
  return `rule-${counter}`;
}

function obj(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function ruleFromWire(raw: unknown): RuleDraft {
  const o = obj(raw);
  const kind = typeof o["kind"] === "string" ? o["kind"] : "";
  const ruleId = typeof o["rule_id"] === "string" ? o["rule_id"] : "";
  const spec = formFor(kind);
  if (spec === undefined || !isKnownRuleKind(kind)) {
    return { known: false, key: nextKey(), kind, rule_id: ruleId, raw };
  }
  return {
    known: true,
    key: nextKey(),
    kind,
    rule_id: ruleId,
    severity: typeof o["severity"] === "string" ? o["severity"] : "",
    applies: appliesToFrom(o["applies_to"]),
    params: spec.from(o["params"]),
  };
}

export function draftFromView(view: PolicyView | undefined, policyId: string): EditorDraft {
  if (view === undefined) {
    return {
      fields: {
        policy_id: policyId,
        display_name: "",
        document_url: "",
        mode: "audit",
        severity: "medium",
      },
      rules: [],
    };
  }
  const p = view.policy;
  return {
    fields: {
      policy_id: p.policy_id,
      display_name: p.display_name,
      document_url: p.document_url ?? "",
      mode: p.mode ?? "audit",
      severity: p.severity,
    },
    rules: p.rules.map((rule) => ruleFromWire(rule)),
  };
}

/** A fresh rule of a kind, with schema defaults and an id not used by `existingIds`. */
export function newRule(kind: KnownRuleKind, existingIds: readonly string[]): KnownRuleDraft {
  const base = kind.replaceAll("_", "-");
  let n = existingIds.length + 1;
  while (existingIds.includes(`${base}-${n}`)) n += 1;
  const spec = formFor(kind);
  if (spec === undefined) throw new Error(`no form for ${kind}`);
  return {
    known: true,
    key: nextKey(),
    kind,
    rule_id: `${base}-${n}`,
    severity: "",
    applies: emptyAppliesTo(),
    params: spec.defaults(),
  };
}

export { KNOWN_RULE_KINDS };

// -- Validation ----------------------------------------------------------------------------------------

export interface RuleErrors {
  readonly header: Errors;
  readonly applies: Errors;
  readonly params: Errors;
}

export interface DraftErrors {
  readonly fields: Errors;
  readonly rulesTotal: string | undefined;
  readonly rules: readonly RuleErrors[];
  readonly ok: boolean;
}

const NONE: Errors = {};

export function validateDraft(draft: EditorDraft, isNew: boolean): DraftErrors {
  const fields = validatePolicyFields(draft.fields, isNew);
  const ids = draft.rules.map((r) => r.rule_id);
  const rules = draft.rules.map((rule): RuleErrors => {
    if (!rule.known) return { header: NONE, applies: NONE, params: NONE };
    const spec = formFor(rule.kind);
    return {
      header: validateRuleHeader(rule.rule_id, rule.severity, ids),
      applies: validateAppliesTo(rule.applies),
      params: spec === undefined ? NONE : spec.validate(rule.params),
    };
  });
  const count = draft.rules.length;
  const rulesTotal =
    count < LIMITS.ruleCount.min || count > LIMITS.ruleCount.max ? V.ruleCount : undefined;
  const ruleOk = rules.every(
    (r) =>
      Object.keys(r.header).length === 0 &&
      Object.keys(r.applies).length === 0 &&
      Object.keys(r.params).length === 0,
  );
  return {
    fields,
    rulesTotal,
    rules,
    ok: Object.keys(fields).length === 0 && rulesTotal === undefined && ruleOk,
  };
}

// -- Wire body -----------------------------------------------------------------------------------------

function ruleToWire(rule: RuleDraft): PolicyRule {
  if (!rule.known) return rule.raw as PolicyRule;
  const spec = formFor(rule.kind);
  const wire: Record<string, unknown> = {
    rule_id: rule.rule_id.trim(),
    kind: rule.kind,
    applies_to: appliesToParams(rule.applies),
    params: spec === undefined ? {} : spec.toParams(rule.params),
  };
  if (rule.severity !== "") wire["severity"] = rule.severity;
  return wire as unknown as PolicyRule;
}

/** The `PUT .../draft` and `POST .../policies` body. Call only on a draft that validates clean. */
export function toBody(draft: EditorDraft): PolicyDraftBody {
  const url = draft.fields.document_url.trim();
  return {
    display_name: draft.fields.display_name.trim(),
    document_url: url === "" ? null : url,
    mode: draft.fields.mode as EnforcementMode,
    severity: draft.fields.severity as PolicySeverity,
    rules: draft.rules.map(ruleToWire),
  };
}

// -- Server refusals -----------------------------------------------------------------------------------

export interface PointerMessage {
  readonly pointer: string;
  readonly detail: string;
}

/** Every JSON pointer the server named: the `errors[]` members and any pointer inside `detail`. */
export function pointersOf(error: ApiError): PointerMessage[] {
  const out: PointerMessage[] = [];
  for (const e of error.problem?.errors ?? []) out.push({ pointer: e.pointer, detail: e.detail });
  const detail = error.problem?.detail ?? "";
  for (const match of detail.matchAll(
    /\/(?:display_name|document_url|mode|severity|rules)[\w./-]*/g,
  )) {
    const pointer = match[0];
    if (!out.some((m) => m.pointer === pointer)) out.push({ pointer, detail });
  }
  return out;
}

export interface MappedPointers {
  /** Messages for policy-level fields, keyed by field name. */
  readonly fields: Readonly<Record<string, string>>;
  /** Messages for a rule, by its index. */
  readonly rules: Readonly<Record<number, readonly string[]>>;
  /** Pointers that could not be placed on a field. */
  readonly unplaced: readonly PointerMessage[];
}

const FIELD_POINTER = /^\/(display_name|document_url|mode|severity)$/;
const RULE_POINTER = /^\/rules\/(\d+)(?:\/.*)?$/;

export function mapPointers(items: readonly PointerMessage[], reason: string): MappedPointers {
  const fields: Record<string, string> = {};
  const rules: Record<number, string[]> = {};
  const unplaced: PointerMessage[] = [];
  for (const item of items) {
    const field = FIELD_POINTER.exec(item.pointer);
    const rule = RULE_POINTER.exec(item.pointer);
    if (field?.[1] !== undefined) fields[field[1]] = `${reason}: ${item.pointer}`;
    else if (rule?.[1] !== undefined) {
      const index = Number(rule[1]);
      (rules[index] ??= []).push(`${reason}: ${item.pointer}`);
    } else unplaced.push(item);
  }
  return { fields, rules, unplaced };
}
