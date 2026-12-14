/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * Reference to a role, scope or asset in a customer system (an Azure resource id, a storage or database URI, a catalog qualified name or a plain name); a pointer, never fetched. A query string, a control character and a user:password@ userinfo are refused, so no SAS token, signed URL or embedded credential can be stored. The user:password@ rule is a not clause that the generated models drop; the character rule is kept.
 */
export type ExternalAssetRef = string;

/**
 * One entitlement a workload identity holds on a target, carried on an ENTITLED_TO edge (1 to 32 per edge). A fragment: it has no schema_version of its own. It records a role, permission grant, ACL or declared access as observed or declared, never a claim that the identity's access is complete (data-plane permissions inside a data service are mostly out of reach) and never a credential. valid_to is set when a later complete collection run no longer sees the entitlement; access_reason explains a conservative mapping.
 */
export interface Entitlement {
  /**
   * How the entitlement is held. Open-ended: readers must tolerate unknown values.
   */
  grant_kind:
    | "azure_role_assignment"
    | "app_role_assignment"
    | "delegated_permission_grant"
    | "directory_role"
    | "data_plane_acl"
    | "declared";
  /**
   * Role or permission name as the source system states it.
   */
  role_or_permission: string;
  /**
   * Reference to the role definition in the source system; null when none.
   */
  role_definition_ref?: ExternalAssetRef | null;
  /**
   * Scope the entitlement applies to (a resource or container reference); null when it is tenant-wide or unknown.
   */
  scope_ref?: ExternalAssetRef | null;
  /**
   * control: manages the resource. data: reads or writes the data inside it.
   */
  plane: "control" | "data";
  access: "read" | "write" | "admin";
  source: "entra_graph" | "azure_resource_graph" | "arm" | "declared" | "connector";
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  first_observed: string;
  /**
   * RFC 3339 timestamp in UTC (Z suffix required; no offsets).
   */
  last_observed: string;
  /**
   * Set when a later complete run no longer sees the entitlement; null while it is still observed.
   */
  valid_to?: string | null;
  /**
   * Machine reason code (snake_case, never free text), for example unmapped_role when an unknown role maps conservatively to admin; null when the mapping is direct.
   */
  access_reason?: string | null;
}
