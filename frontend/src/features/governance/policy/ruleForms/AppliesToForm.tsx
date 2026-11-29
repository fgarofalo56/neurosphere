import type { ReactElement } from "react";
import { EDITOR_STRINGS as S } from "../editorStrings";
import { CheckGroup, TokenListField, type FormProps } from "./fields";
import { ENVIRONMENTS, LIMITS, type AppliesToDraft } from "./validation";

/** `applies_to`: which entities in the domain a rule covers. All lists empty means every entity. */
export function AppliesToForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<AppliesToDraft>): ReactElement {
  const A = LIMITS.appliesTo;
  return (
    <div>
      <TokenListField
        idPrefix={idPrefix}
        name="entity_types"
        legend={S.entityTypes}
        itemLabel="Applies-to entity type"
        items={value.entity_types}
        errors={errors}
        max={A.entityTypes}
        disabled={disabled}
        onChange={(entity_types) => onChange({ ...value, entity_types })}
      />
      <TokenListField
        idPrefix={idPrefix}
        name="tags"
        legend={S.tags}
        itemLabel="Tag"
        items={value.tags}
        errors={errors}
        max={A.tags}
        disabled={disabled}
        onChange={(tags) => onChange({ ...value, tags })}
      />
      <CheckGroup
        idPrefix={idPrefix}
        name="environments"
        legend={S.environments}
        options={ENVIRONMENTS}
        value={value.environments}
        error={errors["environments"]}
        max={A.environments}
        disabled={disabled}
        onChange={(environments) => onChange({ ...value, environments })}
      />
      <TokenListField
        idPrefix={idPrefix}
        name="entity_ids"
        legend={S.entityIds}
        itemLabel="Applies-to entity id"
        items={value.entity_ids}
        errors={errors}
        max={A.entityIds}
        disabled={disabled}
        onChange={(entity_ids) => onChange({ ...value, entity_ids })}
      />
    </div>
  );
}
