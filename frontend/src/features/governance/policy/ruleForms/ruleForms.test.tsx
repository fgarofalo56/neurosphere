import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactElement } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { KNOWN_RULE_KINDS, type KnownRuleKind } from "../types";
import { AppliesToForm, RULE_FORMS, formFor } from "./index";
import * as v from "./validation";

afterEach(cleanup);

// SYNTHETIC values only.

interface Latest {
  current: v.ParamsDraft | undefined;
}

function Host({
  kind,
  latest,
  initial,
}: {
  readonly kind: KnownRuleKind;
  readonly latest: Latest;
  readonly initial?: v.ParamsDraft;
}): ReactElement {
  const spec = RULE_FORMS[kind];
  const [value, setValue] = useState<v.ParamsDraft>(initial ?? spec.defaults());
  latest.current = value;
  return <spec.Form value={value} onChange={setValue} errors={spec.validate(value)} idPrefix="t" />;
}

function mount(kind: KnownRuleKind, initial?: v.ParamsDraft) {
  const latest: Latest = { current: undefined };
  const view = render(
    initial === undefined ? (
      <Host kind={kind} latest={latest} />
    ) : (
      <Host kind={kind} latest={latest} initial={initial} />
    ),
  );
  const spec = RULE_FORMS[kind];
  return {
    user: userEvent.setup(),
    view,
    params: (): Record<string, unknown> => spec.toParams(latest.current as v.ParamsDraft),
    errors: (): v.Errors => spec.validate(latest.current as v.ParamsDraft),
  };
}

async function setNumber(
  user: ReturnType<typeof userEvent.setup>,
  name: RegExp,
  text: string,
): Promise<void> {
  const input = screen.getByLabelText(name);
  await user.clear(input);
  if (text !== "") await user.type(input, text);
}

describe("every known kind has a form", () => {
  it("maps all nine kinds and none else", () => {
    expect([...KNOWN_RULE_KINDS].sort()).toEqual(Object.keys(RULE_FORMS).sort());
    expect(KNOWN_RULE_KINDS).toHaveLength(9);
    expect(formFor("identity_entitlement")).toBeUndefined();
  });

  it.each(KNOWN_RULE_KINDS.map((kind) => [kind]))(
    "%s: the form has no free-text expression, rule-text or code field",
    (kind) => {
      mount(kind as KnownRuleKind);
      expect(document.querySelectorAll("textarea")).toHaveLength(0);
      expect(document.querySelectorAll("input[type='password'], input[type='url']")).toHaveLength(
        0,
      );
      const labels = Array.from(document.querySelectorAll("label, legend")).map(
        (el) => el.textContent ?? "",
      );
      for (const text of labels) {
        expect(text).not.toMatch(/expression|regex|query|script|condition|code|rule text|sql/i);
      }
    },
  );

  it("the applies_to form has typed lists only", () => {
    render(
      <AppliesToForm
        value={v.emptyAppliesTo()}
        onChange={() => undefined}
        errors={{}}
        idPrefix="a"
      />,
    );
    expect(document.querySelectorAll("textarea")).toHaveLength(0);
    expect(screen.getByRole("checkbox", { name: "production" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Tag" })).toBeInTheDocument();
  });
});

describe("typed inputs emit schema-valid params", () => {
  it("model_allow_list: bounded model rows and deployment ids", async () => {
    const { user, params, errors } = mount("model_allow_list");
    await user.click(screen.getByRole("button", { name: "Add model" }));
    await user.type(screen.getByLabelText(/^Model name 1/), "synth-model");
    await user.type(screen.getByLabelText(/^Model version 1/), "2");
    await user.click(screen.getByRole("button", { name: "Add Deployment id" }));
    await user.type(
      screen.getByLabelText(/^Deployment id 1/),
      "commercial:e2e:sandbox:model_deployment:dep-1",
    );
    expect(errors()).toEqual({});
    expect(params()).toEqual({
      allowed_models: [{ model_name: "synth-model", model_version: "2" }],
      allowed_deployment_ids: ["commercial:e2e:sandbox:model_deployment:dep-1"],
    });
    await user.click(screen.getByRole("button", { name: "Remove model 1" }));
    expect(params()["allowed_models"]).toEqual([]);
  });

  it("model_allow_list: an empty version means any version (null) and add stops at the maximum", () => {
    const ids = Array.from({ length: 64 }, (_x, i) => `commercial:e2e:sandbox:dep:d-${i}`);
    const { params } = mount("model_allow_list", {
      models: [{ model_name: "synth-model", model_version: "" }],
      deployment_ids: ids,
    });
    expect(params()["allowed_models"]).toEqual([
      { model_name: "synth-model", model_version: null },
    ]);
    expect(screen.getByRole("button", { name: "Add Deployment id" })).toBeDisabled();
  });

  it("data_sensitivity_access: category checkboxes and enum selects", async () => {
    const { user, params, errors } = mount("data_sensitivity_access");
    expect(errors()["categories"]).toBeDefined();
    await user.click(screen.getByRole("checkbox", { name: "pii" }));
    await user.click(screen.getByRole("checkbox", { name: "phi" }));
    await user.selectOptions(screen.getByLabelText("Access"), "write");
    await user.selectOptions(screen.getByLabelText("Allowed when"), "exception_only");
    expect(errors()).toEqual({});
    expect(params()).toEqual({
      sensitivity_categories: ["pii", "phi"],
      access: "write",
      allowed_when: "exception_only",
    });
  });

  it("residency: geographies and region tokens", async () => {
    const { user, params, errors } = mount("residency");
    await user.click(screen.getByRole("checkbox", { name: "eu eea" }));
    await user.click(screen.getByRole("button", { name: "Add Region" }));
    await user.type(screen.getByLabelText(/^Region 1/), "westeurope");
    expect(errors()).toEqual({});
    expect(params()).toEqual({ allowed_geographies: ["eu_eea"], allowed_regions: ["westeurope"] });
  });

  it("budget: id, bounded percentage, on-breach enum", async () => {
    const { user, params, errors } = mount("budget");
    await user.type(screen.getByLabelText(/^Budget record id/), "budget-synth");
    await setNumber(user, /^Threshold percent/, "1000");
    await user.selectOptions(screen.getByLabelText("On breach"), "propose_cap_change");
    expect(errors()).toEqual({});
    expect(params()).toEqual({
      budget_record_id: "budget-synth",
      threshold_percent: 1000,
      on_breach: "propose_cap_change",
    });
    await setNumber(user, /^Threshold percent/, "1001");
    expect(errors()["threshold_percent"]).toBe("A whole number from 1 to 1000.");
    expect(screen.getByText("A whole number from 1 to 1000.")).toBeInTheDocument();
  });

  it("required_owner: bounded count and a switch", async () => {
    const { user, params, errors } = mount("required_owner");
    await setNumber(user, /^Minimum owners/, "5");
    await user.click(screen.getByRole("switch", { name: "Require an active owner" }));
    expect(errors()).toEqual({});
    expect(params()).toEqual({ min_owners: 5, require_active_owner: false });
    await setNumber(user, /^Minimum owners/, "6");
    expect(errors()["min_owners"]).toBe("A whole number from 1 to 5.");
    await setNumber(user, /^Minimum owners/, "");
    expect(errors()).toEqual({});
    expect(params()).toEqual({ require_active_owner: false });
  });

  it("required_attestation: kind enum and bounded age", async () => {
    const { user, params, errors } = mount("required_attestation");
    await user.selectOptions(screen.getByLabelText("Attestation kind"), "agent_attestation");
    await setNumber(user, /^Maximum age in days/, "730");
    expect(errors()).toEqual({});
    expect(params()).toEqual({ attestation_kind: "agent_attestation", max_age_days: 730 });
    await setNumber(user, /^Maximum age in days/, "731");
    expect(errors()["max_age_days"]).toBeDefined();
    await setNumber(user, /^Maximum age in days/, "");
    expect(errors()["max_age_days"]).toBe("Required.");
  });

  it("required_approval: entity types list (1 to 8) and a switch", async () => {
    const { user, params, errors } = mount("required_approval");
    expect(params()).toEqual({ entity_types: ["agent_version"], block_activation: true });
    await user.click(screen.getByRole("button", { name: "Add Entity type" }));
    await user.type(screen.getByLabelText(/^Entity type 2/), "agent");
    await user.click(screen.getByRole("switch", { name: "Block activation until approved" }));
    expect(errors()).toEqual({});
    expect(params()).toEqual({ entity_types: ["agent_version", "agent"], block_activation: false });
    await user.click(screen.getByRole("button", { name: "Remove Entity type 1" }));
    await user.click(screen.getByRole("button", { name: "Remove Entity type 1" }));
    expect(errors()["entity_types"]).toBe("Add at least 1.");
  });

  it("content_rule: typed categories, parts, count and window; no pattern or text", async () => {
    const { user, params, errors } = mount("content_rule");
    await user.click(screen.getByRole("checkbox", { name: "us ssn" }));
    await user.click(screen.getByRole("checkbox", { name: "email address" }));
    await user.click(screen.getByRole("checkbox", { name: "prompt" }));
    await setNumber(user, /^Minimum findings/, "5");
    await setNumber(user, /^Window in minutes/, "120");
    expect(errors()).toEqual({});
    expect(params()).toEqual({
      detected_categories: ["us_ssn", "email_address"],
      parts: ["prompt"],
      min_count: 5,
      window_minutes: 120,
    });
    await setNumber(user, /^Minimum findings/, "100001");
    expect(errors()["min_count"]).toBeDefined();
    await setNumber(user, /^Window in minutes/, "10081");
    expect(errors()["window_minutes"]).toBeDefined();
  });

  it("registration_required: entity type checkboxes and a bounded grace period", async () => {
    const { user, params, errors } = mount("registration_required");
    expect(params()).toEqual({ entity_types: ["agent"], grace_period_hours: 24 });
    await user.click(screen.getByRole("checkbox", { name: "tool" }));
    await setNumber(user, /^Grace period in hours/, "0");
    expect(errors()).toEqual({});
    expect(params()).toEqual({ entity_types: ["agent", "tool"], grace_period_hours: 0 });
    await setNumber(user, /^Grace period in hours/, "721");
    expect(errors()["grace_period_hours"]).toBeDefined();
  });
});

describe("bounds mirror the schema", () => {
  it("checks list sizes, patterns and duplicates", () => {
    const tags = Array.from({ length: 17 }, (_x, i) => `t${i}`);
    expect(v.validateAppliesTo({ ...v.emptyAppliesTo(), tags })["tags"]).toBe(
      "At most 16 entries.",
    );
    expect(v.validateAppliesTo({ ...v.emptyAppliesTo(), tags: ["a", "a"] })["tags.1"]).toBe(
      "Duplicate entry.",
    );
    expect(
      v.validateAppliesTo({ ...v.emptyAppliesTo(), entity_ids: ["not-a-canonical-id"] })[
        "entity_ids.0"
      ],
    ).toBe("Not in the accepted format.");
    expect(v.validateAppliesTo(v.emptyAppliesTo())).toEqual({});
  });

  it("checks the policy fields and rule ids", () => {
    const ok = {
      policy_id: "pol-a",
      display_name: "A",
      document_url: "https://example.invalid/policy",
      mode: "audit",
      severity: "low",
    };
    expect(v.validatePolicyFields(ok, true)).toEqual({});
    expect(v.validatePolicyFields({ ...ok, display_name: "x".repeat(129) }, true)).toHaveProperty(
      "display_name",
    );
    expect(
      v.validatePolicyFields({ ...ok, document_url: "http://x.invalid/a" }, true),
    ).toHaveProperty("document_url");
    expect(
      v.validatePolicyFields({ ...ok, document_url: "https://x.invalid/a?q=1" }, true),
    ).toHaveProperty("document_url");
    expect(v.validatePolicyFields({ ...ok, policy_id: "Bad Id" }, true)).toHaveProperty(
      "policy_id",
    );
    expect(v.validatePolicyFields({ ...ok, policy_id: "Bad Id" }, false)).toEqual({});
    expect(v.validateRuleHeader("r1", "", ["r1", "r1"])).toHaveProperty("rule_id");
    expect(v.validateRuleHeader("r1", "high", ["r1", "r2"])).toEqual({});
  });
});
