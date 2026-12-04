import { Button, Field, Input, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { EDITOR_STRINGS as S } from "../editorStrings";
import { TokenListField, type FormProps } from "./fields";
import { LIMITS, type ModelAllowListDraft } from "./validation";

const useStyles = makeStyles({
  group: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
    padding: 0,
    border: "none",
    minWidth: 0,
  },
  legend: { fontWeight: tokens.fontWeightSemibold, padding: 0 },
  row: {
    display: "flex",
    alignItems: "end",
    columnGap: tokens.spacingHorizontalS,
    flexWrap: "wrap",
  },
  error: { color: tokens.colorPaletteRedForeground1, fontSize: tokens.fontSizeBase200 },
});

/** `model_allow_list`: allowed model names with an optional version, and allowed deployment ids. */
export function ModelAllowListForm({
  value,
  onChange,
  errors,
  idPrefix,
  disabled,
}: FormProps<ModelAllowListDraft>): ReactElement {
  const styles = useStyles();
  const L = LIMITS.modelAllowList;
  const setModel = (index: number, patch: Partial<ModelAllowListDraft["models"][number]>): void =>
    onChange({
      ...value,
      models: value.models.map((m, i) => (i === index ? { ...m, ...patch } : m)),
    });
  return (
    <div>
      <fieldset className={styles.group}>
        <legend className={styles.legend}>Allowed models</legend>
        {value.models.map((model, index) => {
          const nameError = errors[`models.${index}.model_name`];
          const versionError = errors[`models.${index}.model_version`];
          return (
            <div key={index} className={styles.row}>
              <Field
                label={`Model name ${index + 1}`}
                required
                validationState={nameError === undefined ? "none" : "error"}
                validationMessage={nameError}
              >
                <Input
                  value={model.model_name}
                  disabled={disabled}
                  onChange={(_e, d) => setModel(index, { model_name: d.value })}
                />
              </Field>
              <Field
                label={`Model version ${index + 1}`}
                hint="Empty means any version"
                validationState={versionError === undefined ? "none" : "error"}
                validationMessage={versionError}
              >
                <Input
                  value={model.model_version}
                  disabled={disabled}
                  onChange={(_e, d) => setModel(index, { model_version: d.value })}
                />
              </Field>
              <Button
                disabled={disabled}
                onClick={() =>
                  onChange({ ...value, models: value.models.filter((_m, i) => i !== index) })
                }
              >
                {S.removeItem("model", index + 1)}
              </Button>
            </div>
          );
        })}
        <div>
          <Button
            disabled={disabled === true || value.models.length >= L.models}
            onClick={() =>
              onChange({
                ...value,
                models: [...value.models, { model_name: "", model_version: "" }],
              })
            }
          >
            {S.addItem("model")}
          </Button>
        </div>
        {errors["models"] === undefined ? null : (
          <span role="alert" className={styles.error}>
            {errors["models"]}
          </span>
        )}
      </fieldset>
      <TokenListField
        idPrefix={idPrefix}
        name="deployment_ids"
        legend="Allowed deployments"
        itemLabel="Deployment id"
        items={value.deployment_ids}
        errors={errors}
        max={L.deployments}
        hint="Canonical ids, for example cloud:customer:source:type:id."
        disabled={disabled}
        onChange={(deployment_ids) => onChange({ ...value, deployment_ids })}
      />
    </div>
  );
}
