import type { ReactElement } from "react";
import { NumberField, SelectField, type FormProps } from "./fields";
import { ATTESTATION_KINDS, LIMITS, type RequiredAttestationDraft } from "./validation";

/** `required_attestation`: the attestation kind and how old it may be. */
export function RequiredAttestationForm({
  value,
  onChange,
  errors,
  disabled,
}: FormProps<RequiredAttestationDraft>): ReactElement {
  const b = LIMITS.requiredAttestation.maxAgeDays;
  return (
    <div>
      <SelectField
        label="Attestation kind"
        value={value.attestation_kind}
        options={ATTESTATION_KINDS}
        error={errors["attestation_kind"]}
        disabled={disabled}
        onChange={(attestation_kind) => onChange({ ...value, attestation_kind })}
      />
      <NumberField
        label="Maximum age in days"
        required
        value={value.max_age_days}
        error={errors["max_age_days"]}
        min={b.min}
        max={b.max}
        disabled={disabled}
        onChange={(max_age_days) => onChange({ ...value, max_age_days })}
      />
    </div>
  );
}
