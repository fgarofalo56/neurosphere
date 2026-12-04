import type { PolicyDefinition, PolicyRule } from "./types";

/**
 * Pure structural diff of two policy versions' rule sets (PRP-106 item 2). Rules are matched by
 * `rule_id`. Parameters are walked into leaf paths (`allowed_models[1].model_name`) so a reader
 * sees exactly which value moved. No I/O and no formatting beyond `String(value)`.
 */

/** A value at a path; `null` means the path does not exist on that side. */
export interface PathChange {
  readonly path: string;
  readonly before: string | null;
  readonly after: string | null;
}

export interface ValueChange {
  readonly before: string | null;
  readonly after: string | null;
}

export interface RuleChange {
  readonly ruleId: string;
  readonly kind: ValueChange | null;
  readonly severity: ValueChange | null;
  readonly appliesTo: readonly PathChange[];
  readonly params: readonly PathChange[];
}

export interface VersionDiffResult {
  readonly added: readonly PolicyRule[];
  readonly removed: readonly PolicyRule[];
  readonly changed: readonly RuleChange[];
  readonly unchangedCount: number;
  /** Policy-level mode and severity (the diff covers rules, mode and severity). */
  readonly mode: ValueChange | null;
  readonly severity: ValueChange | null;
  readonly identical: boolean;
}

type Leaf = Map<string, string>;

function walk(value: unknown, path: string, out: Leaf): void {
  if (Array.isArray(value)) {
    if (value.length === 0 && path !== "") out.set(path, "[]");
    value.forEach((entry, index) => walk(entry, `${path}[${index}]`, out));
    return;
  }
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0 && path !== "") out.set(path, "{}");
    for (const [key, entry] of entries) {
      walk(entry, path === "" ? key : `${path}.${key}`, out);
    }
    return;
  }
  out.set(path, value === null || value === undefined ? "null" : String(value));
}

/** Leaf paths of a JSON-like value, `prefix` prepended. Exported for tests. */
export function leafPaths(value: unknown, prefix = ""): Map<string, string> {
  const out: Leaf = new Map();
  walk(value, prefix, out);
  return out;
}

function diffLeaves(before: unknown, after: unknown): PathChange[] {
  const a = leafPaths(before);
  const b = leafPaths(after);
  const paths = [...new Set([...a.keys(), ...b.keys()])].sort();
  const changes: PathChange[] = [];
  for (const path of paths) {
    const x = a.get(path) ?? null;
    const y = b.get(path) ?? null;
    if (x !== y) changes.push({ path, before: x, after: y });
  }
  return changes;
}

function valueChange(before: string | null | undefined, after: string | null | undefined) {
  const x = before ?? null;
  const y = after ?? null;
  return x === y ? null : { before: x, after: y };
}

/** Compare two rules with the same id; null when nothing differs. */
export function diffRule(before: PolicyRule, after: PolicyRule): RuleChange | null {
  const kind = valueChange(before.kind, after.kind);
  const severity = valueChange(before.severity, after.severity);
  const appliesTo = diffLeaves(before.applies_to ?? {}, after.applies_to ?? {});
  const params = diffLeaves(before.params, after.params);
  if (kind === null && severity === null && appliesTo.length === 0 && params.length === 0) {
    return null;
  }
  return { ruleId: after.rule_id, kind, severity, appliesTo, params };
}

/** Diff the rule sets (matched by rule id) of two rule lists. */
export function diffRules(
  before: readonly PolicyRule[],
  after: readonly PolicyRule[],
): Pick<VersionDiffResult, "added" | "removed" | "changed" | "unchangedCount"> {
  const byIdBefore = new Map(before.map((r) => [r.rule_id, r]));
  const byIdAfter = new Map(after.map((r) => [r.rule_id, r]));
  const added = after.filter((r) => !byIdBefore.has(r.rule_id));
  const removed = before.filter((r) => !byIdAfter.has(r.rule_id));
  const changed: RuleChange[] = [];
  let unchangedCount = 0;
  for (const rule of after) {
    const old = byIdBefore.get(rule.rule_id);
    if (old === undefined) continue;
    const change = diffRule(old, rule);
    if (change === null) unchangedCount += 1;
    else changed.push(change);
  }
  return { added, removed, changed, unchangedCount };
}

/** Diff two policy versions: rules by id, plus the policy-level mode and severity. */
export function diffPolicies(
  before: Pick<PolicyDefinition, "rules" | "mode" | "severity">,
  after: Pick<PolicyDefinition, "rules" | "mode" | "severity">,
): VersionDiffResult {
  const rules = diffRules(before.rules, after.rules);
  const mode = valueChange(before.mode, after.mode);
  const severity = valueChange(before.severity, after.severity);
  const identical =
    rules.added.length === 0 &&
    rules.removed.length === 0 &&
    rules.changed.length === 0 &&
    mode === null &&
    severity === null;
  return { ...rules, mode, severity, identical };
}
