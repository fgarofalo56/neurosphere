/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * A CredentialReference narrowed to a Key Vault secret (a managed identity alone cannot hold an endpoint).
 *
 * This interface was referenced by `NotificationChannel`'s JSON-Schema
 * via the `definition` "key_vault_secret_reference".
 */
export type KeyVaultSecretReference = CredentialReference;
/**
 * PRP-86: a CredentialReference to a secret held in AWS Secrets Manager, Google Secret Manager, a Kubernetes Secret or Vault KV (identities alone, managed_identity and workload_identity, cannot hold an endpoint). Accepted only where the deployment enables the kind (core accepted_kinds; none by default until PRP-94) and never on a Government channel (check_credential_reference_cloud).
 *
 * This interface was referenced by `NotificationChannel`'s JSON-Schema
 * via the `definition` "secret_store_reference".
 */
export type SecretStoreReference = CredentialReference;

/**
 * A notification channel (PRP-99; body of admin_kind notification_channel). The endpoint is never a property of this document: it lives in Key Vault and is referenced by endpoint_credential (key_vault_secret only). The one exception is local_sink_url, a plain-HTTP loopback or compose-service URL for local development (core refuses local_sink unless NS_ENV=local). Rules the Pydantic projection drops (if/then) are pinned by tests/contracts/test_governance_a_notifications.py: local_sink requires local_sink_url and local_sink_url requires local_sink; endpoint_credential is null only with local_sink; a webhook channel needs hmac_credential unless local_sink.
 */
export interface NotificationChannel {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Channel id (slug).
   */
  channel_id: string;
  /**
   * Sovereign cloud boundary. Government data is never bridged to Commercial.
   */
  cloud: "commercial" | "government";
  /**
   * Customer segment of the canonical ID grammar.
   */
  customer_id: string;
  /**
   * Owning domain; authorization scope anchor. Canonical ID (canonical_id.schema.json) whose type segment is 'domain'.
   */
  domain_id: string;
  /**
   * Human-readable label shown in the console. Not an identity attribute: never a person's name, UPN or email.
   */
  display_name: string;
  /**
   * Transport. Open-ended: readers must tolerate unknown values. email is declared; PRP-107 may ship it not_built.
   */
  kind: "webhook" | "teams_webhook" | "email";
  /**
   * The one host this channel may call: a lowercase bare DNS hostname (no scheme, port, path or IP literal; the last label starts with a letter), checked against the egress allow-list at send time.
   */
  allowed_host: string;
  /**
   * Key Vault secret holding the endpoint URL or transport settings, or (PRP-86) a reference to a secret in another secret store (secret_store_reference). Null only when local_sink is true.
   */
  endpoint_credential?: KeyVaultSecretReference | null | SecretStoreReference;
  /**
   * Key Vault secret holding the webhook signing material, or (PRP-86) a reference to a secret in another secret store (secret_store_reference). Required (non-null) for kind webhook unless local_sink.
   */
  hmac_credential?: KeyVaultSecretReference | null | SecretStoreReference;
  /**
   * Deliver to local_sink_url instead of the vaulted endpoint. Core refuses it unless NS_ENV=local (PRP-107 clarification 7).
   */
  local_sink?: boolean;
  /**
   * Plain-HTTP loopback or compose-service URL with no query string or userinfo. Present when and only when local_sink is true.
   */
  local_sink_url?: string | null;
  enabled: boolean;
}
/**
 * A reference to a credential, never the credential (A7). One of: an Azure Key Vault secret identifier on the deployment's own cloud (vault.azure.net for Commercial, vault.usgovcloudapi.net for Government), resolved at runtime by managed identity; a managed identity (the client id of a user-assigned one, or no client id for the workload's system-assigned one); and, added by PRP-86 for the platforms of ADR-0010, an AWS Secrets Manager secret ARN, a Google Secret Manager secret version name, a Kubernetes Secret name and key, a Vault KV version 2 mount, path and key, or a workload identity (AWS IAM role ARN or Google service-account email). On AKS with workload identity, no client id means the identity named by the pod's AZURE_CLIENT_ID. Each kind carries exactly its own members. There is deliberately no member that can hold a secret value, connection string, SAS token or key, and every new member refuses known credential formats. Rules JSON Schema cannot express are checked by tests/contracts/validators.py::check_credential_reference_cloud: the vault host matches the cloud of the owning document, and the PRP-86 kinds are refused on a Government document (Government stays Azure-only). Core accepts a kind only where the deployment enables it (the accepted_kinds of the core credential check in neurosphere_core.admin.connectors.references; the two Azure kinds by default until PRP-94 adds readers).
 */
export interface CredentialReference {
  /**
   * key_vault_secret: secret_uri only. managed_identity: managed_identity_client_id, or nothing for the system-assigned identity. On AKS with workload identity, no client id means the identity named by the pod's AZURE_CLIENT_ID. PRP-86: aws_secrets_manager: secret_arn only; gcp_secret_manager: secret_version_name only; kubernetes_secret: kubernetes_secret_name and kubernetes_secret_key only; vault_kv: vault_mount, vault_path and vault_key only; workload_identity: workload_identity_subject only. Government documents use the two Azure kinds only.
   */
  kind:
    | "key_vault_secret"
    | "managed_identity"
    | "aws_secrets_manager"
    | "gcp_secret_manager"
    | "kubernetes_secret"
    | "vault_kv"
    | "workload_identity";
  /**
   * Azure Key Vault secret identifier https://<vault>.vault.azure.net/secrets/<name>[/<version>] or the vault.usgovcloudapi.net equivalent. Same grammar as connectors/v1 credential_ref.vault_ref.
   */
  secret_uri?: string;
  /**
   * Client id (application id GUID, lowercase) of a user-assigned managed identity. An identifier, not a credential.
   */
  managed_identity_client_id?: string;
  /**
   * aws_secrets_manager: the full ARN of an AWS Secrets Manager secret, arn:aws:secretsmanager:<region>:<12-digit account>:secret:<name>-<6 characters>. Format from https://docs.aws.amazon.com/service-authorization/latest/reference/list_awssecretsmanager.html (arn:${Partition}:secretsmanager:${Region}:${Account}:secret:${SecretId}) and https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_CreateSecret.html (the name is followed by a hyphen and six random characters; name characters are ASCII letters, numbers and /_+=.@-, 1 to 512 characters; ARN at most 2048 characters; bounded here to 1024, which holds every name of at most 512 characters), observed 2026-12-21. Only the commercial aws partition is accepted (https://docs.aws.amazon.com/IAM/latest/UserGuide/reference-arns.html lists aws, aws-cn and aws-us-gov): aws-us-gov and aws-cn ARNs, and cn- or us-gov- regions, are refused. Pattern derived from the documented prose at those URLs (2026-12-21); no regex on page. The region part follows the codes listed at https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html. The alphabet of the six-character suffix is not documented (NOT FOUND): it is bounded to printable ASCII without whitespace, '#', '/', ':' or '?', which is a bound, not the vendor's rule.
   */
  secret_arn?: string;
  /**
   * gcp_secret_manager: the resource name of a Google Secret Manager secret version, projects/<project id>/secrets/<secret id>/versions/<version number or latest>. Format from https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions/access (projects/* /secrets/* /versions/*, latest is an alias) and https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions (version ids start at 1); secret id rules from https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets/create (letters, numerals, - and _, at most 255 characters); project id rules from https://docs.cloud.google.com/resource-manager/docs/creating-managing-projects (6 to 30 lowercase letters, digits or hyphens, starting with a letter, not ending with a hyphen); all observed 2026-12-21. Pattern derived from the documented prose at those URLs (2026-12-21); no regex on page. Not stated by the pages (NOT FOUND): whether the project number may replace the project id (only the id is accepted), a minimum secret id length (bounded to 1) and a maximum version number (bounded to 19 digits). The location-scoped form of regional secrets is not accepted.
   */
  secret_version_name?: string;
  /**
   * kubernetes_secret: name of a Secret in the workload's own namespace (no namespace member). A valid DNS subdomain name per https://kubernetes.io/docs/concepts/configuration/secret/ and https://kubernetes.io/docs/concepts/overview/working-with-objects/names/: at most 253 characters, lowercase alphanumerics, '-' or '.', starting and ending with an alphanumeric (observed 2026-12-21). Pattern derived from the documented prose at that URL (2026-12-21); no regex on page.
   */
  kubernetes_secret_name?: string;
  /**
   * kubernetes_secret: the data key inside the Secret. Keys consist of alphanumeric characters, '-', '_' or '.' per https://kubernetes.io/docs/concepts/configuration/secret/ (observed 2026-12-21); pattern derived from that prose, no regex on page. No maximum key length is documented (NOT FOUND): it is bounded to 253 characters, and the path-like keys . and .. are refused; both are bounds, not the vendor's rule.
   */
  kubernetes_secret_key?: string;
  /**
   * vault_kv: path of the KV version 2 secrets engine mount (for example secret). https://developer.hashicorp.com/vault/api-docs/system/mounts says only 'Use ASCII printable characters' for a mount path, and https://developer.hashicorp.com/vault/api-docs/secret/kv/kv-v2 documents GET /:secret-mount-path/data/:path (observed 2026-12-21). No further character rule is documented (NOT FOUND): each '/'-separated segment is bounded to 1 to 64 printable ASCII characters without whitespace, '#', ':' or '?', at most 8 segments, no . or .. segment; this is a bound, not the vendor's rule. The Vault address is deployment configuration, never a member here.
   */
  vault_mount?: string;
  /**
   * vault_kv: path of the secret inside the mount (the :path of https://developer.hashicorp.com/vault/api-docs/secret/kv/kv-v2, observed 2026-12-21). No character rule is documented (NOT FOUND): each '/'-separated segment is bounded to 1 to 64 printable ASCII characters without whitespace, '#', ':' or '?', at most 16 segments, no . or .. segment; this is a bound, not the vendor's rule. The version is not a member: the latest version is read.
   */
  vault_path?: string;
  /**
   * vault_kv: the field of the secret's data object to read (keys of the inner data object of the https://developer.hashicorp.com/vault/api-docs/secret/kv/kv-v2 read response, observed 2026-12-21). No character rule is documented (NOT FOUND): bounded to 1 to 64 printable ASCII characters without whitespace, '#', '/', ':' or '?'; this is a bound, not the vendor's rule.
   */
  vault_key?: string;
  /**
   * workload_identity: the cloud identity the workload assumes, an identifier and never a credential. Either an AWS IAM role ARN arn:aws:iam::<12-digit account>:role/<path><role name> or a Google service-account email <account id>@<project id>.iam.gserviceaccount.com. Role ARN syntax from https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html (arn:aws:iam::account:role/role-name-with-path, region blank); role name [\w+=,.@-], 1 to 64 characters, from https://docs.aws.amazon.com/IAM/latest/APIReference/API_CreateRole.html; path characters from the narrower prose of https://docs.aws.amazon.com/IAM/latest/UserGuide/reference-arns.html (alphanumerics and / + = , . @ _ -), not the wider printable-ASCII API path regex, because the narrower rule is the one IAM states for paths in ARNs. Service-account id from https://docs.cloud.google.com/iam/docs/reference/rest/v1/projects.serviceAccounts/create (6 to 30 characters matching [a-z]([-a-z0-9]*[a-z0-9])) and the email format from https://docs.cloud.google.com/iam/docs/service-accounts-create; project id rules from https://docs.cloud.google.com/resource-manager/docs/creating-managing-projects. All observed 2026-12-21; the whole-value patterns are derived from that prose (no page gives one). Only the commercial aws partition is accepted. Google default service accounts outside iam.gserviceaccount.com are not accepted.
   */
  workload_identity_subject?: string;
}
