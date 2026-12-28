/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * One runtime setting the operator manages from the console instead of environment variables (PRP-45). setting_key selects which typed member is present: exactly the member named by setting_key is set and no other. Each member holds endpoints, Azure resource ids and a CredentialReference only, never a key, token or connection string. enabled false keeps the configuration but disables the component (the first-run checklist reports it as disabled). Core validates the per-key rule again (ADMIN_KIND_MODELS, PRP-65) because the generated Pydantic model carries every member as optional.
 */
export interface SystemSetting {
  /**
   * Contract version of the document, major 1 with additive minor revisions (ADR-0004).
   */
  schema_version: string;
  /**
   * Open-ended: readers must tolerate unknown values.
   */
  setting_key:
    | "copilot"
    | "judge"
    | "search"
    | "scan"
    | "mcp_server"
    | "write_target"
    | "interaction_capture"
    | "notifications"
    | "enforcement";
  enabled: boolean;
  copilot?: ModelEndpointSetting;
  judge?: ModelEndpointSetting;
  search?: SearchSetting;
  scan?: ScanSetting;
  mcp_server?: McpServerSetting;
  write_target?: WriteTargetSetting;
  interaction_capture?: InteractionCaptureSetting;
  notifications?: NotificationsSetting;
  enforcement?: EnforcementSetting;
}
/**
 * An Azure OpenAI / Foundry model deployment used by the copilot or the evaluation judge.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "model_endpoint".
 */
export interface ModelEndpointSetting {
  /**
   * HTTPS URL with no query string, fragment or userinfo (so no SAS or signed URL can be stored).
   */
  endpoint: string;
  /**
   * Model deployment name.
   */
  deployment: string;
  api_version: string;
  resource_id: string | null;
  credential: CredentialReference;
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
/**
 * Azure AI Search service and index used for catalog and evidence search.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "search".
 */
export interface SearchSetting {
  /**
   * HTTPS URL with no query string, fragment or userinfo (so no SAS or signed URL can be stored).
   */
  endpoint: string;
  index_name: string;
  resource_id: string | null;
  credential: CredentialReference;
}
/**
 * Scheduled discovery scan over the listed subscriptions or resource groups.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "scan".
 */
export interface ScanSetting {
  interval_seconds: number;
  /**
   * @minItems 1
   * @maxItems 64
   */
  scopes: [string, ...string[]];
  credential: CredentialReference;
}
/**
 * The NeuroSphere MCP server endpoint published to clients (PRP-22).
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "mcp_server".
 */
export interface McpServerSetting {
  /**
   * HTTPS URL with no query string, fragment or userinfo (so no SAS or signed URL can be stored).
   */
  endpoint: string;
  resource_id: string | null;
  credential: CredentialReference | null;
}
/**
 * Resource the action executor writes to (an API Management gateway or a Foundry project).
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "write_target".
 */
export interface WriteTargetSetting {
  target_kind: "apim" | "foundry";
  /**
   * Azure Resource Manager resource id (/subscriptions/<guid>/resourceGroups/<name>/providers/<namespace>/<type>/<name>...).
   */
  resource_id: string;
  credential: CredentialReference;
}
/**
 * Where captured interaction content is stored and how it is encrypted (PRP-99). kek_uri is a Key Vault key identifier only (https://<vault>.vault.azure.net or usgovcloudapi.net /keys/<name>[/<32 hex version>]); it is null only when kek_provider is local_development and is required when it is key_vault_key. The vault suffix must match the cloud of the deployment (tests/contracts/validators.py::check_kek_uri_cloud). Capture itself stays off until an approved capture_policy_change.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "interaction_capture".
 */
export interface InteractionCaptureSetting {
  /**
   * Where the key-encryption key lives. Open-ended: readers must tolerate unknown values.
   */
  kek_provider: "key_vault_key" | "local_development";
  /**
   * Key Vault key identifier of the key-encryption key; null only for local_development.
   */
  kek_uri: string | null;
  /**
   * Azure Resource Manager resource id (/subscriptions/<guid>/resourceGroups/<name>/providers/<namespace>/<type>/<name>...).
   */
  content_storage_account_resource_id: string;
  content_container: string;
  credential: CredentialReference;
  max_content_chars_per_interaction?: number;
  shed_capture_at_queue_percent?: number;
}
/**
 * Notification sender limits and the egress allow-list (PRP-99). Hostnames only; every channel's allowed_host must be on this list at send time.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "notifications".
 */
export interface NotificationsSetting {
  /**
   * @minItems 1
   * @maxItems 32
   */
  egress_allowed_hosts: [string, ...string[]];
  max_attempts?: number;
  retry_base_seconds?: number;
  dedup_window_seconds?: number;
}
/**
 * Policy decision service limits (PRP-99). The SDK guard fails open by default (owner decision GD-8); enforcement modes live on EnforcementBinding and default to audit.
 *
 * This interface was referenced by `SystemSetting`'s JSON-Schema
 * via the `definition` "enforcement".
 */
export interface EnforcementSetting {
  decision_cache_ttl_seconds?: number;
  /**
   * Open-ended: readers must tolerate unknown values.
   */
  sdk_failure_mode?: "fail_open" | "fail_closed";
  decide_rate_limit_per_minute?: number;
}
