import type { ReactElement } from "react";
import { CheckGroup, NumberField, type FormProps } from "./fields";
import { LIMITS, REGISTRATION_ENTITY_TYPES, type RegistrationDraft } from "./validation";

/** `registration_required`: entity types that must be registered within a grace period. */
export function RegistrationRequiredForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<RegistrationDraft>): ReactElement {
  const L = LIMITS.registration;
  return (
    <div>
      <CheckGroup
        idPrefix={idPrefix}
        name="entity_types"
        legend="Entity types that must be registered"
        options={REGISTRATION_ENTITY_TYPES}
        value={value.entity_types}
        error={errors["entity_types"]}
        max={L.entityTypes.max}
        disabled={disabled}
        onChange={(entity_types) => onChange({ ...value, entity_types })}
      />
      <NumberField
        label="Grace period in hours"
        value={value.grace_period_hours}
        error={errors["grace_period_hours"]}
        min={L.graceHours.min}
        max={L.graceHours.max}
        hint={`${L.graceHours.min} to ${L.graceHours.max}. Empty uses the default of 24.`}
        disabled={disabled}
        onChange={(grace_period_hours) => onChange({ ...value, grace_period_hours })}
      />
    </div>
  );
}
