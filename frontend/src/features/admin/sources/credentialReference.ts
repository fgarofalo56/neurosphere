import type { CredentialReference, CredentialReferenceKind } from "./types";

/** Same shapes as the CredentialReference contract; a client-side hint, the API is the authority. */
export const KEY_VAULT_URI =
  /^https:\/\/[a-z][a-z0-9-]{1,22}[a-z0-9]\.vault\.(azure\.net|usgovcloudapi\.net)\/secrets\/[A-Za-z0-9-]{1,127}(\/[0-9a-f]{32})?$/;
export const CLIENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export type CredentialKind = "none" | CredentialReferenceKind;

/** `value` is the text of the reference; kinds with several parts join them (see `KIND_SPECS`). */
export interface CredentialDraft {
  readonly kind: CredentialKind;
  readonly value: string;
}

export const EMPTY_CREDENTIAL: CredentialDraft = { kind: "none", value: "" };

/** The kinds an Azure deployment resolves, and the default until the API has answered. */
export const AZURE_KINDS: readonly CredentialReferenceKind[] = [
  "key_vault_secret",
  "managed_identity",
];

interface KindSpec {
  /** Name in the type selector. */
  readonly option: string;
  /** Label of the value field. */
  readonly label: string;
  /** Short name in a table cell. */
  readonly short: string;
  readonly pattern: RegExp;
  readonly problem: string;
}

const NEVER = "A secret value is never accepted here.";
const VAULT_PART = '[!"$-.0-9;->@-~]';
const VAULT_PATH = `${VAULT_PART}{1,64}(?:/${VAULT_PART}{1,64}){0,15}`;

export const KIND_SPECS: Readonly<Record<CredentialReferenceKind, KindSpec>> = {
  key_vault_secret: {
    option: "Key Vault secret reference",
    label: "Key Vault secret URI",
    short: "Key Vault",
    pattern: KEY_VAULT_URI,
    problem: `Enter a Key Vault secret URI such as https://<vault>.vault.azure.net/secrets/<name>. ${NEVER}`,
  },
  managed_identity: {
    option: "Managed identity",
    label: "Managed identity client id",
    short: "Managed identity",
    pattern: CLIENT_ID,
    problem: `Enter the managed identity client id (a GUID). ${NEVER}`,
  },
  aws_secrets_manager: {
    option: "AWS Secrets Manager secret",
    label: "Secret ARN",
    short: "AWS Secrets Manager",
    pattern:
      /^arn:aws:secretsmanager:[a-z]{2}-[a-z]+-[0-9]{1,2}:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]{1,512}-[^\s#/:?]{6}$/,
    problem: `Enter the full secret ARN: arn:aws:secretsmanager:<region>:<account>:secret:<name>-<suffix>. ${NEVER}`,
  },
  gcp_secret_manager: {
    option: "Google Secret Manager secret",
    label: "Secret version name",
    short: "Google Secret Manager",
    pattern:
      /^projects\/[a-z][a-z0-9-]{4,28}[a-z0-9]\/secrets\/[A-Za-z0-9_-]{1,255}\/versions\/(latest|[1-9][0-9]{0,18})$/,
    problem: `Enter projects/<project id>/secrets/<name>/versions/<number or latest>. ${NEVER}`,
  },
  kubernetes_secret: {
    option: "Kubernetes Secret",
    label: "Secret name and key",
    short: "Kubernetes Secret",
    pattern: /^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?\/(?!\.{1,2}$)[A-Za-z0-9._-]{1,253}$/,
    problem: `Enter <secret name>/<key>. ${NEVER}`,
  },
  vault_kv: {
    option: "Vault or OpenBao secret",
    label: "Mount, path and key",
    short: "Vault",
    pattern: new RegExp(`^${VAULT_PATH}#${VAULT_PATH}#${VAULT_PART}{1,64}$`),
    problem: `Enter <mount>#<path>#<key>. ${NEVER}`,
  },
};

/** Text that has the shape of a credential value, whichever kind is selected. */
const VALUE_SHAPES: readonly RegExp[] = [
  /-----BEGIN/,
  /(?:AKIA|ASIA)[A-Z0-9]{16}/,
  /eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\./,
  /\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}/,
  /\bsk-[A-Za-z0-9_-]{20,}/,
  /\bhv[sbr]\.[A-Za-z0-9_-]{20,}/,
  /(?:AccountKey|SharedAccessKey|password|pwd)\s*=/i,
  /\bsig=[A-Za-z0-9%+/=]{20,}/,
  /:\/\/[^\s/@:]*:[^\s/@]+@/,
];

export function looksLikeAValue(text: string): boolean {
  return VALUE_SHAPES.some((shape) => shape.test(text));
}

/** The kinds to offer: what the API reports, in this page's order; Azure's when it says nothing. */
export function offeredKinds(
  reported: readonly string[] | undefined,
): readonly CredentialReferenceKind[] {
  if (reported === undefined || reported.length === 0) return AZURE_KINDS;
  return (Object.keys(KIND_SPECS) as CredentialReferenceKind[]).filter((k) => reported.includes(k));
}

/** A message when the draft does not look like a reference, or undefined when it does. */
export function credentialProblem(draft: CredentialDraft): string | undefined {
  if (draft.kind === "none") return undefined;
  const value = draft.value.trim();
  if (looksLikeAValue(value)) {
    return `This looks like a credential itself. Enter a reference to it. ${NEVER}`;
  }
  // An empty client id means the worker's system-assigned identity.
  if (draft.kind === "managed_identity" && value === "") return undefined;
  const spec = KIND_SPECS[draft.kind];
  const dotted = draft.kind === "vault_kv" && /(?:^|[/#])\.{1,2}(?:[/#]|$)/.test(value);
  return spec.pattern.test(value) && !dotted ? undefined : spec.problem;
}

/** The reference sent to the API, or null for none. Call only when `credentialProblem` is clear. */
export function toReference(draft: CredentialDraft): CredentialReference | null {
  const value = draft.value.trim();
  switch (draft.kind) {
    case "none":
      return null;
    case "key_vault_secret":
      return { kind: "key_vault_secret", secret_uri: value };
    case "managed_identity":
      return value === ""
        ? { kind: "managed_identity" }
        : { kind: "managed_identity", managed_identity_client_id: value };
    case "aws_secrets_manager":
      return { kind: "aws_secrets_manager", secret_arn: value };
    case "gcp_secret_manager":
      return { kind: "gcp_secret_manager", secret_version_name: value };
    case "kubernetes_secret": {
      const [name = "", key = ""] = value.split("/");
      return {
        kind: "kubernetes_secret",
        kubernetes_secret_name: name,
        kubernetes_secret_key: key,
      };
    }
    case "vault_kv": {
      const [mount = "", path = "", key = ""] = value.split("#");
      return { kind: "vault_kv", vault_mount: mount, vault_path: path, vault_key: key };
    }
  }
}

function referenceText(ref: CredentialReference): string {
  switch (ref.kind) {
    case "key_vault_secret":
      return ref.secret_uri ?? "";
    case "managed_identity":
      return ref.managed_identity_client_id ?? "";
    case "aws_secrets_manager":
      return ref.secret_arn ?? "";
    case "gcp_secret_manager":
      return ref.secret_version_name ?? "";
    case "kubernetes_secret":
      return `${ref.kubernetes_secret_name ?? ""}/${ref.kubernetes_secret_key ?? ""}`;
    case "vault_kv":
      return `${ref.vault_mount ?? ""}#${ref.vault_path ?? ""}#${ref.vault_key ?? ""}`;
  }
}

export function fromReference(ref: CredentialReference | null | undefined): CredentialDraft {
  if (ref === null || ref === undefined) return EMPTY_CREDENTIAL;
  return { kind: ref.kind, value: referenceText(ref) };
}

/** Short text for a table cell. */
export function describeReference(ref: CredentialReference | null | undefined): string {
  if (ref === null || ref === undefined) return "None";
  const text = referenceText(ref);
  const shown = ref.kind === "managed_identity" && text === "" ? "system-assigned" : text;
  return `${KIND_SPECS[ref.kind].short}: ${shown}`;
}
