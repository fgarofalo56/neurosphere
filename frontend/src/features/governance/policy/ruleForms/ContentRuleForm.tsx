import type { ReactElement } from "react";
import { CheckGroup, NumberField, type FormProps } from "./fields";
import { CONTENT_PARTS, DETECTED_CATEGORIES, LIMITS, type ContentRuleDraft } from "./validation";

/**
 * `content_rule`: counts detector findings by category from interaction metadata, never content.
 * Typed parameters only: categories, parts, a minimum count and a window. The schema has no
 * pattern, expression or text parameter, so this form has no such box.
 */
export function ContentRuleForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<ContentRuleDraft>): ReactElement {
  const L = LIMITS.contentRule;
  return (
    <div>
      <CheckGroup
        idPrefix={idPrefix}
        name="detected_categories"
        legend="Detected categories"
        options={DETECTED_CATEGORIES}
        value={value.detected_categories}
        error={errors["detected_categories"]}
        max={L.categories.max}
        disabled={disabled}
        onChange={(detected_categories) => onChange({ ...value, detected_categories })}
      />
      <CheckGroup
        idPrefix={idPrefix}
        name="parts"
        legend="Content parts (none selected means all)"
        options={CONTENT_PARTS}
        value={value.parts}
        error={errors["parts"]}
        max={L.parts}
        disabled={disabled}
        onChange={(parts) => onChange({ ...value, parts })}
      />
      <NumberField
        label="Minimum findings"
        value={value.min_count}
        error={errors["min_count"]}
        min={L.minCount.min}
        max={L.minCount.max}
        hint={`${L.minCount.min} to ${L.minCount.max}. Empty uses the default of 1.`}
        disabled={disabled}
        onChange={(min_count) => onChange({ ...value, min_count })}
      />
      <NumberField
        label="Window in minutes"
        value={value.window_minutes}
        error={errors["window_minutes"]}
        min={L.windowMinutes.min}
        max={L.windowMinutes.max}
        hint={`${L.windowMinutes.min} to ${L.windowMinutes.max}. Empty uses the default of 60.`}
        disabled={disabled}
        onChange={(window_minutes) => onChange({ ...value, window_minutes })}
      />
    </div>
  );
}
