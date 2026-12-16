import { describe, expect, it } from "vitest";
import {
  SENTENCE_RULE_KINDS,
  fallbackSentence,
  joinWords,
  policyHeadline,
  policySentence,
} from "./policy-sentence";

const FALLBACK = { name: "Customer data policy", description: "Keeps customer data safe" };

describe("policySentence templates", () => {
  it("model_allow_list names the models and counts deployments", () => {
    expect(
      policySentence({
        kind: "model_allow_list",
        params: {
          allowed_models: [
            { model_name: "gpt-4o", model_version: "2024-08" },
            { model_name: "mini", model_version: null },
          ],
          allowed_deployment_ids: ["a:b:c:d", "a:b:c:e"],
        },
      }),
    ).toBe("Agents may use only gpt-4o (2024-08) and mini or 2 approved deployments.");
  });

  it("model_allow_list never writes a deployment id into the sentence", () => {
    const text = policySentence({
      kind: "model_allow_list",
      params: { allowed_models: [], allowed_deployment_ids: ["commercial:acme:prod:dep"] },
    });
    expect(text).toBe("Agents may use only 1 approved deployment.");
    expect(text).not.toContain("commercial:");
  });

  it("model_allow_list with nothing listed says so", () => {
    expect(policySentence({ kind: "model_allow_list", params: {} })).toBe(
      "Agents may use only approved models, and none are listed yet.",
    );
  });

  it("data_sensitivity_access reads the access and the condition as words", () => {
    expect(
      policySentence({
        kind: "data_sensitivity_access",
        params: {
          sensitivity_categories: ["personal_data", "health"],
          access: "read_or_write",
          allowed_when: "agent_version_approved",
        },
      }),
    ).toBe(
      "Agents may read or write personal data and health data only when the agent version is approved.",
    );
  });

  it("data_sensitivity_access tolerates missing fields", () => {
    expect(policySentence({ kind: "data_sensitivity_access", params: {} })).toBe(
      "Agents may access sensitive data only when approved.",
    );
  });

  it("residency lists geographies and counts regions", () => {
    expect(
      policySentence({
        kind: "residency",
        params: { allowed_geographies: ["us", "eu"], allowed_regions: ["eastus"] },
      }),
    ).toBe("Data must stay in us and eu and 1 named region.");
    expect(policySentence({ kind: "residency", params: {} })).toBe(
      "Data must stay in approved locations, and none are listed yet.",
    );
  });

  it("budget reads the breach action", () => {
    expect(
      policySentence({ kind: "budget", params: { threshold_percent: 80, on_breach: "alert" } }),
    ).toBe("Raise an alert when spending reaches 80% of its budget.");
    expect(
      policySentence({
        kind: "budget",
        params: { threshold_percent: 100, on_breach: "propose_cap_change" },
      }),
    ).toBe("Propose a new spending cap when spending reaches 100% of its budget.");
    expect(policySentence({ kind: "budget", params: { on_breach: "freeze_all" } })).toBe(
      "Act (freeze all) when spending reaches its threshold.",
    );
  });

  it("required_owner handles one, many, zero and an inactive allowance", () => {
    expect(policySentence({ kind: "required_owner", params: { min_owners: 1 } })).toBe(
      "Everything needs at least 1 owner, and the owner must be active.",
    );
    expect(
      policySentence({
        kind: "required_owner",
        params: { min_owners: 3, require_active_owner: false },
      }),
    ).toBe("Everything needs at least 3 owners.");
    expect(policySentence({ kind: "required_owner", params: { min_owners: 0 } })).toBe(
      "Owners are not required.",
    );
    expect(policySentence({ kind: "required_owner", params: {} })).toBe(
      "Everything needs at least 1 owner, and the owner must be active.",
    );
  });

  it("required_attestation uses the singular and plural of days", () => {
    expect(
      policySentence({
        kind: "required_attestation",
        params: { attestation_kind: "owner_recertification", max_age_days: 90 },
      }),
    ).toBe("An owner recertification is required at least every 90 days.");
    expect(
      policySentence({
        kind: "required_attestation",
        params: { attestation_kind: "agent_attestation", max_age_days: 1 },
      }),
    ).toBe("An agent attestation is required at least every 1 day.");
    expect(policySentence({ kind: "required_attestation", params: {} })).toBe(
      "An attestation is required and must stay current.",
    );
  });

  it("required_approval says whether activation is blocked", () => {
    expect(
      policySentence({
        kind: "required_approval",
        params: { entity_types: ["agent_version"], block_activation: true },
      }),
    ).toBe("Changes to agent version need an approval before they can be activated.");
    expect(policySentence({ kind: "required_approval", params: { block_activation: false } })).toBe(
      "Changes need an approval, but are not blocked while they wait.",
    );
  });

  it("content_rule covers the single and the threshold case", () => {
    expect(
      policySentence({
        kind: "content_rule",
        params: {
          detected_categories: ["pii"],
          min_count: 1,
          window_minutes: 60,
          parts: ["prompt"],
        },
      }),
    ).toBe("Flag any pii found in prompt within 60 minutes.");
    expect(
      policySentence({
        kind: "content_rule",
        params: { detected_categories: ["pii", "secrets"], min_count: 5, window_minutes: 1 },
      }),
    ).toBe("Flag pii and secrets found 5 or more times within 1 minute.");
    expect(policySentence({ kind: "content_rule", params: {} })).toBe(
      "Flag any sensitive content found.",
    );
  });

  it("registration_required handles a grace period and none", () => {
    expect(
      policySentence({
        kind: "registration_required",
        params: { entity_types: ["agent"], grace_period_hours: 24 },
      }),
    ).toBe("New agent entries must be registered within 24 hours.");
    expect(
      policySentence({ kind: "registration_required", params: { grace_period_hours: 0 } }),
    ).toBe("New entries must be registered straight away.");
    expect(
      policySentence({
        kind: "registration_required",
        params: { entity_types: ["agent"], grace_period_hours: 1 },
      }),
    ).toBe("New agent entries must be registered within 1 hour.");
  });

  it("covers every kind in the template list", () => {
    for (const kind of SENTENCE_RULE_KINDS) {
      const text = policySentence({ kind, params: {} }, FALLBACK);
      expect(text).not.toBe(fallbackSentence(FALLBACK));
      expect(text.endsWith(".")).toBe(true);
    }
  });
});

describe("policySentence fallback and odd input", () => {
  it("a kind without a template uses the policy name and description", () => {
    expect(policySentence({ kind: "identity_entitlement", params: { x: 1 } }, FALLBACK)).toBe(
      "Customer data policy: Keeps customer data safe.",
    );
  });

  it("falls back to the name alone, the description alone or a plain statement", () => {
    expect(policySentence({ kind: "future_kind" }, { name: "Only name" })).toBe("Only name.");
    expect(policySentence({ kind: "future_kind" }, { description: "Only text." })).toBe(
      "Only text.",
    );
    expect(policySentence({ kind: "future_kind" })).toBe("This policy has no written summary.");
    expect(policySentence({ kind: "future_kind" }, { name: "  ", description: null })).toBe(
      "This policy has no written summary.",
    );
  });

  it("does not treat a prototype key as a template", () => {
    expect(policySentence({ kind: "constructor", params: {} }, FALLBACK)).toBe(
      "Customer data policy: Keeps customer data safe.",
    );
  });

  it("tolerates params that are not an object", () => {
    expect(policySentence({ kind: "budget", params: "nope" })).toBe(
      "Raise an alert when spending reaches its threshold.",
    );
    expect(policySentence({ kind: "residency", params: [1, 2] })).toBe(
      "Data must stay in approved locations, and none are listed yet.",
    );
    expect(policySentence({ kind: "required_owner", params: null })).toBe(
      "Everything needs at least 1 owner, and the owner must be active.",
    );
  });
});

describe("policyHeadline", () => {
  it("uses the first rule and says how many more follow", () => {
    const rules = [
      { kind: "required_owner", params: { min_owners: 2 } },
      { kind: "budget", params: {} },
      { kind: "residency", params: {} },
    ];
    expect(policyHeadline(rules.slice(0, 1))).toBe(
      "Everything needs at least 2 owners, and the owner must be active.",
    );
    expect(policyHeadline(rules)).toBe(
      "Everything needs at least 2 owners, and the owner must be active. 2 more rules follow.",
    );
    expect(policyHeadline(rules.slice(0, 2))).toContain("1 more rule follows.");
  });

  it("uses the fallback for a policy with no rules", () => {
    expect(policyHeadline([], FALLBACK)).toBe("Customer data policy: Keeps customer data safe.");
    expect(policyHeadline(undefined, FALLBACK)).toBe(
      "Customer data policy: Keeps customer data safe.",
    );
  });
});

describe("joinWords", () => {
  it("joins zero, one, two and three items", () => {
    expect(joinWords([])).toBe("");
    expect(joinWords(["a"])).toBe("a");
    expect(joinWords(["a", "b"])).toBe("a and b");
    expect(joinWords(["a", "b", "c"])).toBe("a, b and c");
  });
});
