import type { ReactElement } from "react";
import { SwitchField, TokenListField, type FormProps } from "./fields";
import { LIMITS, type RequiredApprovalDraft } from "./validation";

/** `required_approval`: entity types that need an approval and whether activation is blocked. */
export function RequiredApprovalForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<RequiredApprovalDraft>): ReactElement {
  return (
    <div>
      <TokenListField
        idPrefix={idPrefix}
        name="entity_types"
        legend="Entity types that need approval"
        itemLabel="Entity type"
        items={value.entity_types}
        errors={errors}
        max={LIMITS.requiredApproval.entityTypes.max}
        hint="Lowercase snake_case type names such as agent_version."
        disabled={disabled}
        onChange={(entity_types) => onChange({ ...value, entity_types })}
      />
      <SwitchField
        label="Block activation until approved"
        checked={value.block_activation}
        disabled={disabled}
        onChange={(block_activation) => onChange({ ...value, block_activation })}
      />
    </div>
  );
}
