import type { ReactElement } from "react";
import { LabelStatusBanner } from "./LabelSourceBanner";
import { ENTITY_STRINGS as S, systemName } from "./strings";
import type { GroundingSourceLabelFields } from "./types";

interface Props {
  readonly domain: string;
  readonly entity: GroundingSourceLabelFields;
}

/**
 * Definition rows for a grounding source on the entity page: the steward-declared sensitivity,
 * the customer labels read from a label system, and how far label sources reach. A declared value
 * always wins over a label; a label never lowers it. The value a label would give comes from the
 * label mapping, which the Customer labels page edits, so this page says that and does not guess.
 */
export function SensitivityRows({ domain, entity }: Props): ReactElement {
  const declared = (entity.sensitivity_categories ?? []).filter((c) => c !== "");
  const labels = entity.external_labels ?? [];
  const hasDeclared = declared.length > 0;
  return (
    <>
      <dt>{S.sensitivity}</dt>
      <dd data-testid="sensitivity-value">
        {hasDeclared ? (
          <>
            {declared.join(", ")} <span data-testid="sensitivity-source">({S.stewardValue})</span>
          </>
        ) : labels.length > 0 ? (
          <span data-testid="sensitivity-source">{S.followsLabels}</span>
        ) : (
          <span data-testid="sensitivity-source">{S.notAssessed}</span>
        )}
      </dd>
      <dt>{S.labels}</dt>
      <dd data-testid="customer-labels">
        {labels.length === 0 ? (
          S.noLabels
        ) : (
          <ul>
            {labels.map((label) => (
              <li
                key={`${label.system}|${label.label_kind}|${label.label_id}`}
                data-testid="customer-label"
              >
                {label.label_name} ({systemName(label.system)}, {label.label_kind})
                {hasDeclared ? <span data-testid="label-overridden"> {S.overridden}</span> : null}
              </li>
            ))}
          </ul>
        )}
      </dd>
      <dt>{S.coverage}</dt>
      <dd data-testid="label-coverage">
        <LabelStatusBanner domain={domain} />
      </dd>
    </>
  );
}
