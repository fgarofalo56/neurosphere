import {
  Button,
  Checkbox,
  Field,
  Input,
  Select,
  Switch,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import type { ReactElement } from "react";
import { EDITOR_STRINGS as S } from "../editorStrings";
import type { Errors } from "./validation";

/** Typed inputs shared by the rule forms. Every input has a visible label; errors are linked. */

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
  options: { display: "flex", flexWrap: "wrap", columnGap: tokens.spacingHorizontalM },
  error: { color: tokens.colorPaletteRedForeground1, fontSize: tokens.fontSizeBase200 },
  hint: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  row: {
    display: "flex",
    alignItems: "end",
    columnGap: tokens.spacingHorizontalS,
    flexWrap: "wrap",
  },
  grow: { flexGrow: 1, minWidth: "200px" },
});

export interface FormProps<D> {
  readonly value: D;
  readonly onChange: (next: D) => void;
  /** Field-level messages keyed by the draft path (`threshold_percent`, `models.0.model_name`). */
  readonly errors: Errors;
  /** Unique per rule on the page, so ids never collide. */
  readonly idPrefix: string;
  readonly disabled?: boolean;
}

const humanize = (value: string): string => value.replaceAll("_", " ");

export function NumberField({
  label,
  value,
  onChange,
  error,
  min,
  max,
  required = false,
  disabled,
  hint,
}: {
  readonly label: string;
  readonly value: string;
  readonly onChange: (next: string) => void;
  readonly error?: string | undefined;
  readonly min: number;
  readonly max: number;
  readonly required?: boolean;
  readonly disabled?: boolean | undefined;
  readonly hint?: string;
}): ReactElement {
  return (
    <Field
      label={label}
      required={required}
      hint={hint ?? `${min} to ${max}`}
      validationState={error === undefined ? "none" : "error"}
      validationMessage={error}
    >
      <Input
        inputMode="numeric"
        value={value}
        disabled={disabled}
        onChange={(_e, d) => onChange(d.value)}
      />
    </Field>
  );
}

export function SelectField({
  label,
  value,
  options,
  onChange,
  error,
  disabled,
  labels,
}: {
  readonly label: string;
  readonly value: string;
  readonly options: readonly string[];
  readonly onChange: (next: string) => void;
  readonly error?: string | undefined;
  readonly disabled?: boolean | undefined;
  readonly labels?: Readonly<Record<string, string>>;
}): ReactElement {
  return (
    <Field
      label={label}
      validationState={error === undefined ? "none" : "error"}
      validationMessage={error}
    >
      <Select value={value} disabled={disabled} onChange={(_e, d) => onChange(d.value)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {labels?.[option] ?? humanize(option)}
          </option>
        ))}
      </Select>
    </Field>
  );
}

export function SwitchField({
  label,
  checked,
  onChange,
  disabled,
}: {
  readonly label: string;
  readonly checked: boolean;
  readonly onChange: (next: boolean) => void;
  readonly disabled?: boolean | undefined;
}): ReactElement {
  return (
    <Switch
      label={label}
      checked={checked}
      disabled={disabled}
      onChange={(_e, d) => onChange(d.checked)}
    />
  );
}

/** A bounded enum selection as a labelled checkbox group. */
export function CheckGroup({
  idPrefix,
  name,
  legend,
  options,
  value,
  onChange,
  error,
  max,
  disabled,
}: {
  readonly idPrefix: string;
  readonly name: string;
  readonly legend: string;
  readonly options: readonly string[];
  readonly value: readonly string[];
  readonly onChange: (next: string[]) => void;
  readonly error?: string | undefined;
  readonly max: number;
  readonly disabled?: boolean | undefined;
}): ReactElement {
  const styles = useStyles();
  const errorId = `${idPrefix}-${name}-error`;
  return (
    <fieldset className={styles.group} aria-describedby={error === undefined ? undefined : errorId}>
      <legend className={styles.legend}>{legend}</legend>
      <div className={styles.options}>
        {options.map((option) => {
          const checked = value.includes(option);
          return (
            <Checkbox
              key={option}
              label={humanize(option)}
              checked={checked}
              disabled={disabled === true || (!checked && value.length >= max)}
              onChange={(_e, d) =>
                onChange(
                  d.checked === true
                    ? [...value, option]
                    : value.filter((existing) => existing !== option),
                )
              }
            />
          );
        })}
      </div>
      <span className={styles.hint}>{S.atMost(max)}</span>
      {error === undefined ? null : (
        <span id={errorId} role="alert" className={styles.error}>
          {error}
        </span>
      )}
    </fieldset>
  );
}

/** A bounded list of short tokens with add and remove, up to `max` entries. */
export function TokenListField({
  idPrefix,
  name,
  legend,
  itemLabel,
  items,
  onChange,
  errors,
  max,
  hint,
  disabled,
}: {
  readonly idPrefix: string;
  readonly name: string;
  readonly legend: string;
  readonly itemLabel: string;
  readonly items: readonly string[];
  readonly onChange: (next: string[]) => void;
  readonly errors: Errors;
  readonly max: number;
  readonly hint?: string;
  readonly disabled?: boolean | undefined;
}): ReactElement {
  const styles = useStyles();
  const listError = errors[name];
  const errorId = `${idPrefix}-${name}-error`;
  return (
    <fieldset
      className={styles.group}
      aria-describedby={listError === undefined ? undefined : errorId}
    >
      <legend className={styles.legend}>{legend}</legend>
      {hint === undefined ? null : <span className={styles.hint}>{hint}</span>}
      {items.map((item, index) => {
        const error = errors[`${name}.${index}`];
        return (
          <div key={index} className={styles.row}>
            <div className={styles.grow}>
              <Field
                label={`${itemLabel} ${index + 1}`}
                validationState={error === undefined ? "none" : "error"}
                validationMessage={error}
              >
                <Input
                  value={item}
                  disabled={disabled}
                  onChange={(_e, d) =>
                    onChange(items.map((existing, i) => (i === index ? d.value : existing)))
                  }
                />
              </Field>
            </div>
            <Button
              disabled={disabled}
              onClick={() => onChange(items.filter((_x, i) => i !== index))}
            >
              {S.removeItem(itemLabel, index + 1)}
            </Button>
          </div>
        );
      })}
      <div>
        <Button
          disabled={disabled === true || items.length >= max}
          onClick={() => onChange([...items, ""])}
        >
          {S.addItem(itemLabel)}
        </Button>{" "}
        <span className={styles.hint}>{S.atMost(max)}</span>
      </div>
      {listError === undefined ? null : (
        <span id={errorId} role="alert" className={styles.error}>
          {listError}
        </span>
      )}
    </fieldset>
  );
}
