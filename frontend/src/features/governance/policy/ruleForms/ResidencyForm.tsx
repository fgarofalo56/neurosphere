import type { ReactElement } from "react";
import { CheckGroup, TokenListField, type FormProps } from "./fields";
import { GEOGRAPHIES, LIMITS, type ResidencyDraft } from "./validation";

/** `residency`: allowed geographies (enum) and provider region tokens. */
export function ResidencyForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<ResidencyDraft>): ReactElement {
  return (
    <div>
      <CheckGroup
        idPrefix={idPrefix}
        name="geographies"
        legend="Allowed geographies"
        options={GEOGRAPHIES}
        value={value.geographies}
        error={errors["geographies"]}
        max={LIMITS.residency.geographies}
        disabled={disabled}
        onChange={(geographies) => onChange({ ...value, geographies })}
      />
      <TokenListField
        idPrefix={idPrefix}
        name="regions"
        legend="Allowed regions"
        itemLabel="Region"
        items={value.regions}
        errors={errors}
        max={LIMITS.residency.regions}
        hint="Lowercase provider region tokens."
        disabled={disabled}
        onChange={(regions) => onChange({ ...value, regions })}
      />
    </div>
  );
}
