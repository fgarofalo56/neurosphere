import type { ComponentType } from "react";
import { isKnownRuleKind, type KnownRuleKind } from "../types";
import { BudgetForm } from "./BudgetForm";
import { ContentRuleForm } from "./ContentRuleForm";
import { DataSensitivityAccessForm } from "./DataSensitivityAccessForm";
import { ModelAllowListForm } from "./ModelAllowListForm";
import { RegistrationRequiredForm } from "./RegistrationRequiredForm";
import { RequiredApprovalForm } from "./RequiredApprovalForm";
import { RequiredAttestationForm } from "./RequiredAttestationForm";
import { RequiredOwnerForm } from "./RequiredOwnerForm";
import { ResidencyForm } from "./ResidencyForm";
import type { FormProps } from "./fields";
import * as v from "./validation";

export { AppliesToForm } from "./AppliesToForm";
export type { FormProps } from "./fields";
export { isKnownRuleKind };

/** One rule kind: its form, schema defaults, wire <-> draft conversion and bounds checks. */
export interface RuleFormSpec {
  readonly Form: ComponentType<FormProps<v.ParamsDraft>>;
  readonly defaults: () => v.ParamsDraft;
  readonly from: (params: unknown) => v.ParamsDraft;
  readonly validate: (draft: v.ParamsDraft) => v.Errors;
  readonly toParams: (draft: v.ParamsDraft) => Record<string, unknown>;
}

interface TypedSpec<D> {
  readonly Form: ComponentType<FormProps<D>>;
  readonly defaults: () => D;
  readonly from: (params: unknown) => D;
  readonly validate: (draft: D) => v.Errors;
  readonly toParams: (draft: D) => Record<string, unknown>;
}

/** Each spec is typed on its own draft; the registry erases that, keyed by kind. */
function spec<D>(typed: TypedSpec<D>): RuleFormSpec {
  return typed as unknown as RuleFormSpec;
}

export const RULE_FORMS: Readonly<Record<KnownRuleKind, RuleFormSpec>> = {
  model_allow_list: spec({
    Form: ModelAllowListForm,
    defaults: v.modelAllowListDefaults,
    from: v.modelAllowListFrom,
    validate: v.validateModelAllowList,
    toParams: v.modelAllowListParams,
  }),
  data_sensitivity_access: spec({
    Form: DataSensitivityAccessForm,
    defaults: v.dataSensitivityDefaults,
    from: v.dataSensitivityFrom,
    validate: v.validateDataSensitivity,
    toParams: v.dataSensitivityParams,
  }),
  residency: spec({
    Form: ResidencyForm,
    defaults: v.residencyDefaults,
    from: v.residencyFrom,
    validate: v.validateResidency,
    toParams: v.residencyParams,
  }),
  budget: spec({
    Form: BudgetForm,
    defaults: v.budgetDefaults,
    from: v.budgetFrom,
    validate: v.validateBudget,
    toParams: v.budgetParams,
  }),
  required_owner: spec({
    Form: RequiredOwnerForm,
    defaults: v.requiredOwnerDefaults,
    from: v.requiredOwnerFrom,
    validate: v.validateRequiredOwner,
    toParams: v.requiredOwnerParams,
  }),
  required_attestation: spec({
    Form: RequiredAttestationForm,
    defaults: v.requiredAttestationDefaults,
    from: v.requiredAttestationFrom,
    validate: v.validateRequiredAttestation,
    toParams: v.requiredAttestationParams,
  }),
  required_approval: spec({
    Form: RequiredApprovalForm,
    defaults: v.requiredApprovalDefaults,
    from: v.requiredApprovalFrom,
    validate: v.validateRequiredApproval,
    toParams: v.requiredApprovalParams,
  }),
  content_rule: spec({
    Form: ContentRuleForm,
    defaults: v.contentRuleDefaults,
    from: v.contentRuleFrom,
    validate: v.validateContentRule,
    toParams: v.contentRuleParams,
  }),
  registration_required: spec({
    Form: RegistrationRequiredForm,
    defaults: v.registrationDefaults,
    from: v.registrationFrom,
    validate: v.validateRegistration,
    toParams: v.registrationParams,
  }),
};

/** The form of a kind, or `undefined` for a kind this console version has no editor for. */
export function formFor(kind: string): RuleFormSpec | undefined {
  return isKnownRuleKind(kind) ? RULE_FORMS[kind] : undefined;
}
