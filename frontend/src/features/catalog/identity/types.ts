/**
 * Wire shapes of the PRP-118 catalog identity routes (services/api/neurosphere_api/catalog/identity).
 * Entitlements say who COULD access what; "not_collected" means unknown, never "no access".
 */

export const RUN_AS_KINDS = [
  "managed_identity_user",
  "managed_identity_system",
  "service_principal",
  "app_registration",
  "entra_agent_id",
  "other",
] as const;
export type RunAsKind = (typeof RUN_AS_KINDS)[number];

/** Entity types that can run as an identity (the `runs_as` contract's source types). */
export const RUN_AS_SUBJECT_TYPES = [
  "agent",
  "agent_version",
  "tool",
  "service",
  "mcp_server",
] as const;

/** Form types that offer the optional "Runs as" field on create (model_deployment is not one). */
export const RUN_AS_FORM_TYPES = ["agent", "tool", "mcp_server"] as const;

export function isRunAsSubject(entityType: string): boolean {
  return (RUN_AS_SUBJECT_TYPES as readonly string[]).includes(entityType);
}

export function offersRunAsField(formType: string): boolean {
  return (RUN_AS_FORM_TYPES as readonly string[]).includes(formType);
}

export type CollectionState = "collected" | "partial" | "not_collected" | "failed";

export interface EntitlementView {
  readonly edge_id: string;
  readonly target_id: string;
  readonly target_type: string;
  readonly target_name: string;
  readonly grant_kind: string;
  readonly role_or_permission: string;
  readonly scope_ref: string | null;
  readonly plane: "control" | "data";
  readonly access: "read" | "write" | "admin";
  readonly access_reason: string | null;
  readonly source: string;
  readonly first_observed: string;
  readonly last_observed: string;
  readonly valid_to: string | null;
}

export interface IdentityView {
  readonly identity_id: string;
  readonly display_name: string;
  readonly identity_kind: string;
  readonly client_id: string | null;
  readonly resource_id: string | null;
  readonly discovery: string;
  readonly runs_as_edge_id: string;
  readonly runs_as_status: string;
  readonly collection: CollectionState;
  readonly collection_reason: string | null;
  readonly collected_at: string | null;
  readonly planes: readonly string[];
  readonly unmatched_targets: number | null;
  readonly entitlements: readonly EntitlementView[];
  readonly entitlements_truncated: boolean;
}

export interface SubjectIdentityResponse {
  readonly subject_id: string;
  readonly identities: readonly IdentityView[];
  readonly truncated: boolean;
  readonly domain_ids: readonly string[];
}

export interface RunAsValue {
  readonly kind: RunAsKind;
  readonly clientId: string;
  readonly resourceId: string;
}

export const EMPTY_RUN_AS: RunAsValue = {
  kind: "managed_identity_user",
  clientId: "",
  resourceId: "",
};

export interface RunAsBody {
  readonly subject_id: string;
  readonly identity_kind: RunAsKind;
  readonly client_id?: string;
  readonly resource_id?: string;
}

const GUID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const RESOURCE = /^\/subscriptions\/[A-Za-z0-9._-]+(\/[A-Za-z0-9._()-]+)*$/;

/** True when the person left the optional field empty (nothing is sent). */
export function runAsIsEmpty(value: RunAsValue): boolean {
  return value.clientId.trim() === "" && value.resourceId.trim() === "";
}

/** Field-level problems; the server checks again (`invalid_identity_ref`). */
export function runAsProblems(value: RunAsValue): { clientId?: string; resourceId?: string } {
  const out: { clientId?: string; resourceId?: string } = {};
  const client = value.clientId.trim();
  const resource = value.resourceId.trim();
  if (client !== "" && !GUID.test(client)) out.clientId = "client";
  if (resource !== "" && !RESOURCE.test(resource)) out.resourceId = "resource";
  return out;
}

export function runAsBody(subjectId: string, value: RunAsValue): RunAsBody {
  const client = value.clientId.trim();
  const resource = value.resourceId.trim();
  return {
    subject_id: subjectId,
    identity_kind: value.kind,
    ...(client !== "" && { client_id: client }),
    ...(resource !== "" && { resource_id: resource }),
  };
}
