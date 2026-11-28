import type { ReactElement } from "react";
import { NumberField, SwitchField, type FormProps } from "./fields";
import { LIMITS, type RequiredOwnerDraft } from "./validation";

/** `required_owner`: how many owners an entity needs and whether one must be active. */
export function RequiredOwnerForm({
  value,
  onChange,
  errors,
  disabled,
}: FormProps<RequiredOwnerDraft>): ReactElement {
  const b = LIMITS.requiredOwner.minOwners;
  return (
    <div>
      <NumberField
        label="Minimum owners"
        value={value.min_owners}
        error={errors["min_owners"]}
        min={b.min}
        max={b.max}
        hint={`${b.min} to ${b.max}. Empty uses the default of 1.`}
        disabled={disabled}
        onChange={(min_owners) => onChange({ ...value, min_owners })}
      />
      <SwitchField
        label="Require an active owner"
        checked={value.require_active_owner}
        disabled={disabled}
        onChange={(require_active_owner) => onChange({ ...value, require_active_owner })}
      />
    </div>
  );
}
