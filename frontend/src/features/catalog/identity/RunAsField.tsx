import { Dropdown, Field, Input, Option, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { IDENTITY_STRINGS } from "./strings";
import { RUN_AS_KINDS, runAsProblems, type RunAsKind, type RunAsValue } from "./types";

const S = IDENTITY_STRINGS.field;

const useStyles = makeStyles({
  group: {
    display: "flex",
    flexDirection: "column",
    gap: tokens.spacingVerticalS,
    border: `1px solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusMedium,
    padding: tokens.spacingHorizontalM,
    margin: 0,
  },
});

export interface RunAsFieldProps {
  readonly value: RunAsValue;
  readonly onChange: (value: RunAsValue) => void;
  /** Show field problems (after the person tried to submit). */
  readonly showProblems?: boolean;
}

/** Optional run-as identity: kind plus a client id and/or an Azure resource id. */
export function RunAsField({
  value,
  onChange,
  showProblems = false,
}: RunAsFieldProps): ReactElement {
  const styles = useStyles();
  const problems = showProblems ? runAsProblems(value) : {};
  return (
    <fieldset className={styles.group} data-testid="run-as-field">
      <legend>{S.legend}</legend>
      <p>{S.hint}</p>
      <Field label={S.kind}>
        <Dropdown
          data-testid="run-as-kind"
          value={S.kinds[value.kind] ?? value.kind}
          selectedOptions={[value.kind]}
          onOptionSelect={(_e, d) => {
            onChange({ ...value, kind: (d.optionValue ?? value.kind) as RunAsKind });
          }}
        >
          {RUN_AS_KINDS.map((k) => (
            <Option key={k} value={k}>
              {S.kinds[k] ?? k}
            </Option>
          ))}
        </Dropdown>
      </Field>
      <Field
        label={S.clientId}
        hint={S.clientIdHint}
        validationMessage={problems.clientId === undefined ? undefined : S.badClientId}
      >
        <Input
          data-testid="run-as-client-id"
          value={value.clientId}
          onChange={(_e, d) => {
            onChange({ ...value, clientId: d.value });
          }}
        />
      </Field>
      <Field
        label={S.resourceId}
        hint={S.resourceIdHint}
        validationMessage={problems.resourceId === undefined ? undefined : S.badResourceId}
      >
        <Input
          data-testid="run-as-resource-id"
          value={value.resourceId}
          onChange={(_e, d) => {
            onChange({ ...value, resourceId: d.value });
          }}
        />
      </Field>
    </fieldset>
  );
}
