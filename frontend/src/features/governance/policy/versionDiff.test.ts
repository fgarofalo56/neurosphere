import { describe, expect, it } from "vitest";
import type { PolicyRule } from "./types";
import { diffPolicies, diffRule, diffRules, leafPaths } from "./ruleDiff";

// SYNTHETIC rules only.

function rule(
  ruleId: string,
  kind: string,
  params: Record<string, unknown>,
  extra: Record<string, unknown> = {},
): PolicyRule {
  return { rule_id: ruleId, kind, params, ...extra } as unknown as PolicyRule;
}

const MODELS_V1 = rule(
  "model-allow",
  "model_allow_list",
  { allowed_models: [{ model_name: "alpha", model_version: "1" }] },
  { applies_to: { entity_types: ["agent_version"] } },
);
const MODELS_V2 = rule(
  "model-allow",
  "model_allow_list",
  {
    allowed_models: [
      { model_name: "alpha", model_version: "1" },
      { model_name: "beta", model_version: "2" },
    ],
  },
  { applies_to: { entity_types: ["agent_version", "agent"] } },
);
const OWNER = rule("owner-required", "required_owner", { min_owners: 1 });
const ATTEST = rule("attestation-fresh", "required_attestation", {
  attestation_kind: "owner_recertification",
  max_age_days: 90,
});

describe("leafPaths", () => {
  it("walks objects and arrays into sorted-able leaf paths", () => {
    const leaves = leafPaths({ a: { b: 1 }, list: [{ x: "y" }, 2], empty: [] });
    expect([...leaves.entries()].sort()).toEqual([
      ["a.b", "1"],
      ["empty", "[]"],
      ["list[0].x", "y"],
      ["list[1]", "2"],
    ]);
  });
});

describe("diffRules", () => {
  it("reports an added rule", () => {
    const diff = diffRules([OWNER], [OWNER, ATTEST]);
    expect(diff.added.map((r) => r.rule_id)).toEqual(["attestation-fresh"]);
    expect(diff.removed).toEqual([]);
    expect(diff.changed).toEqual([]);
    expect(diff.unchangedCount).toBe(1);
  });

  it("reports a removed rule", () => {
    const diff = diffRules([OWNER, ATTEST], [OWNER]);
    expect(diff.removed.map((r) => r.rule_id)).toEqual(["attestation-fresh"]);
    expect(diff.added).toEqual([]);
  });

  it("reports changed parameter paths with old and new values", () => {
    const diff = diffRules([MODELS_V1], [MODELS_V2]);
    expect(diff.added).toEqual([]);
    expect(diff.removed).toEqual([]);
    const [change] = diff.changed;
    expect(change?.ruleId).toBe("model-allow");
    expect(change?.params).toEqual([
      { path: "allowed_models[1].model_name", before: null, after: "beta" },
      { path: "allowed_models[1].model_version", before: null, after: "2" },
    ]);
    expect(change?.appliesTo).toEqual([{ path: "entity_types[1]", before: null, after: "agent" }]);
    expect(change?.kind).toBeNull();
  });

  it("reports a changed scalar parameter", () => {
    const before = rule("a", "required_owner", { min_owners: 1, require_active_owner: true });
    const after = rule("a", "required_owner", { min_owners: 2, require_active_owner: true });
    const change = diffRule(before, after);
    expect(change?.params).toEqual([{ path: "min_owners", before: "1", after: "2" }]);
  });

  it("reports a changed kind and rule severity", () => {
    const before = rule("a", "required_owner", { min_owners: 1 }, { severity: "low" });
    const after = rule("a", "required_attestation", { min_owners: 1 }, { severity: "high" });
    const change = diffRule(before, after);
    expect(change?.kind).toEqual({ before: "required_owner", after: "required_attestation" });
    expect(change?.severity).toEqual({ before: "low", after: "high" });
  });

  it("matches by rule id, not by position", () => {
    const diff = diffRules([OWNER, ATTEST], [ATTEST, OWNER]);
    expect(diff.changed).toEqual([]);
    expect(diff.unchangedCount).toBe(2);
  });

  it("returns null for identical rules", () => {
    expect(diffRule(OWNER, { ...OWNER })).toBeNull();
  });
});

describe("diffPolicies", () => {
  const base = { mode: "audit", severity: "high" } as const;

  it("is identical for the same rule set, mode and severity", () => {
    const diff = diffPolicies(
      { ...base, rules: [MODELS_V1, OWNER] } as never,
      { ...base, rules: [OWNER, MODELS_V1] } as never,
    );
    expect(diff.identical).toBe(true);
    expect(diff.added).toEqual([]);
    expect(diff.removed).toEqual([]);
    expect(diff.changed).toEqual([]);
    expect(diff.mode).toBeNull();
    expect(diff.severity).toBeNull();
  });

  it("combines added, removed and changed rules and a mode change", () => {
    const diff = diffPolicies(
      { ...base, rules: [MODELS_V1, OWNER] } as never,
      { mode: "enforce", severity: "high", rules: [MODELS_V2, ATTEST] } as never,
    );
    expect(diff.identical).toBe(false);
    expect(diff.added.map((r) => r.rule_id)).toEqual(["attestation-fresh"]);
    expect(diff.removed.map((r) => r.rule_id)).toEqual(["owner-required"]);
    expect(diff.changed.map((c) => c.ruleId)).toEqual(["model-allow"]);
    expect(diff.mode).toEqual({ before: "audit", after: "enforce" });
    expect(diff.severity).toBeNull();
  });
});
