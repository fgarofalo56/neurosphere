import { Field, Input, Select } from "@fluentui/react-components";
import type { ReactElement } from "react";
import {
  AZURE_KINDS,
  KIND_SPECS,
  credentialProblem,
  type CredentialDraft,
  type CredentialKind,
} from "./credentialReference";
import type { CredentialReferenceKind } from "./types";

/**
 * A credential REFERENCE only: the name of a secret or an identity, in the kinds the deployment can
 * resolve. Anything that does not look like one is blocked before sending; the API remains the
 * authority.
 */
export function CredentialReferenceField({
  value,
  onChange,
  allowNone = true,
  allowKeyVault = true,
  kinds = AZURE_KINDS,
  serverError,
}: {
  readonly value: CredentialDraft;
  readonly onChange: (next: CredentialDraft) => void;
  readonly allowNone?: boolean;
  readonly allowKeyVault?: boolean;
  readonly kinds?: readonly CredentialReferenceKind[];
  readonly serverError?: string | undefined;
}): ReactElement {
  const problem = credentialProblem(value);
  const touched = value.value.trim() !== "";
  const message = serverError ?? (touched ? problem : undefined);
  const offered = kinds.filter((kind) => allowKeyVault || kind !== "key_vault_secret");
  // A stored reference of a kind that is no longer offered stays visible until it is changed.
  const options =
    value.kind === "none" || offered.includes(value.kind) ? offered : [...offered, value.kind];
  return (
    <>
      <Field label="Credential type">
        <Select
          value={value.kind}
          onChange={(_e, d) => onChange({ kind: d.value as CredentialKind, value: "" })}
        >
          {allowNone ? <option value="none">None</option> : null}
          {options.map((kind) => (
            <option key={kind} value={kind}>
              {KIND_SPECS[kind].option}
            </option>
          ))}
        </Select>
      </Field>
      {value.kind === "none" ? null : (
        <Field
          label={KIND_SPECS[value.kind].label}
          required={value.kind !== "managed_identity"}
          validationState={message === undefined ? "none" : "error"}
          validationMessage={message}
          hint={
            value.kind !== "managed_identity"
              ? "A reference only. Never paste a key, token or connection string."
              : "Leave empty to use the system-assigned identity. On AKS, empty means the pod's workload identity (AZURE_CLIENT_ID). Never paste a key or token."
          }
        >
          <Input
            autoComplete="off"
            value={value.value}
            onChange={(_e, d) => onChange({ ...value, value: d.value })}
          />
        </Field>
      )}
    </>
  );
}
