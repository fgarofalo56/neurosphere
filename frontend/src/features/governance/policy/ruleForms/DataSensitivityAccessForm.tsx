import type { ReactElement } from "react";
import { CheckGroup, SelectField, type FormProps } from "./fields";
import {
  ACCESS_KINDS,
  ALLOWED_WHEN,
  LIMITS,
  SENSITIVITY_CATEGORIES,
  type DataSensitivityDraft,
} from "./validation";

/** `data_sensitivity_access`: sensitivity categories, access kind and what allows the access. */
export function DataSensitivityAccessForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<DataSensitivityDraft>): ReactElement {
  return (
    <div>
      <CheckGroup
        idPrefix={idPrefix}
        name="categories"
        legend="Sensitivity categories"
        options={SENSITIVITY_CATEGORIES}
        value={value.categories}
        error={errors["categories"]}
        max={LIMITS.dataSensitivity.categories.max}
        disabled={disabled}
        onChange={(categories) => onChange({ ...value, categories })}
      />
      <SelectField
        label="Access"
        value={value.access}
        options={ACCESS_KINDS}
        error={errors["access"]}
        disabled={disabled}
        onChange={(access) => onChange({ ...value, access })}
      />
      <SelectField
        label="Allowed when"
        value={value.allowed_when}
        options={ALLOWED_WHEN}
        error={errors["allowed_when"]}
        disabled={disabled}
        onChange={(allowed_when) => onChange({ ...value, allowed_when })}
      />
    </div>
  );
}
