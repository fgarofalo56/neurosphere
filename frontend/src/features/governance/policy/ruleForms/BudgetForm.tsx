import { Field, Input } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { NumberField, SelectField, type FormProps } from "./fields";
import { LIMITS, ON_BREACH, type BudgetDraft } from "./validation";

/** `budget`: a budget record id, the percentage of its limit and what to do on a breach. */
export function BudgetForm({
  value,
  onChange,
  errors,
  disabled,
}: FormProps<BudgetDraft>): ReactElement {
  const t = LIMITS.budget.thresholdPercent;
  return (
    <div>
      <Field
        label="Budget record id"
        required
        hint="Letters, digits, dot, underscore, colon or hyphen; up to 128 characters."
        validationState={errors["budget_record_id"] === undefined ? "none" : "error"}
        validationMessage={errors["budget_record_id"]}
      >
        <Input
          value={value.budget_record_id}
          disabled={disabled}
          onChange={(_e, d) => onChange({ ...value, budget_record_id: d.value })}
        />
      </Field>
      <NumberField
        label="Threshold percent"
        required
        value={value.threshold_percent}
        error={errors["threshold_percent"]}
        min={t.min}
        max={t.max}
        disabled={disabled}
        onChange={(threshold_percent) => onChange({ ...value, threshold_percent })}
      />
      <SelectField
        label="On breach"
        value={value.on_breach}
        options={ON_BREACH}
        error={errors["on_breach"]}
        disabled={disabled}
        onChange={(on_breach) => onChange({ ...value, on_breach })}
      />
    </div>
  );
}
