# Agent run-as identities and Entra entitlements

Status date: 2026-12-18. This runbook covers PRP-118: declaring the workload identity an agent,
agent version, tool, service or MCP server runs as, collecting what that identity is entitled to
from Microsoft Graph and Azure Resource Manager, and reading the result on the entity page. It is
built and tested against synthetic fakes only. No run against a real tenant has happened yet: that
is OPEN until the live run (PRP-136).

Entitlements answer "what could this identity access". They are not observed access: the data
access page and the lineage views show what was actually read or written.

## Declaring a run-as identity

A run-as identity is always declared by a person. NeuroSphere does not infer one from telemetry or
from Azure: the verification record (`docs/connectors/verification/entra-identity.md`) found no
documented field it could rely on.

- On the registration form, agents, tools and MCP servers have an optional "Runs as" field: an
  identity kind and a client id (a GUID), an Azure resource id, or both. It is sent after the
  entity is saved, and the result panel says whether it was saved.
- On an entity page, the "Run-as identities" row has a "Declare run-as identity" button for every
  subject type, including agent versions and services.

Both call `POST /api/v1/catalog/identity/domains/{domain}/run-as` and need `catalog.curate` on that
domain. The identity id comes from cloud, customer and the client id (or, without one, the resource
id), so declaring the same identity again reuses the entity. A declared identity is never changed
by a later declaration. The generic catalog create, import and update routes refuse a
`workload_identity` with reason `identity_route_required`, so the run-as route is the only way to
write one by hand.

## Connector setup (operator steps)

The `entra_identity` connector reads only the identities that a `runs_as` edge in its domains
points at. It never lists the users, groups or service principals of the tenant.

1. Give the NeuroSphere worker a managed identity. The connector accepts only the
   `managed_identity` credential kind; a Key Vault secret is not supported yet.
2. Grant that identity the Microsoft Graph application permissions below and have a tenant admin
   consent to them. Grant only what you want collected.
3. For each Azure scope whose role assignments you want read, give the identity a role holding
   `Microsoft.Authorization/roleAssignments/read`, for example the built-in Reader role.
4. Create the connector configuration in the admin console with kind `entra_identity`, the
   domains to cover, and the settings below.

| Surface | Graph permission (least privilege) | Setting |
|---|---|---|
| Service principal lookup and app role assignments | `Application.Read.All` | always on |
| Delegated permission grants | `Directory.Read.All` | `include_delegated_grants` (default off) |
| Directory role membership | `RoleManagement.Read.Directory` | `include_directory_roles` (default off) |
| Azure role assignments | Azure role with `Microsoft.Authorization/roleAssignments/read` per scope | `arm_scopes` |

`Directory.Read.All` reads far more than grants. Turn on `include_delegated_grants` only when that
is acceptable for the tenant.

Settings:

- `tenant_id`: the Entra tenant id.
- `arm_scopes`: comma-separated subscription, resource group or management group ids, up to 16.
  Anything else is refused with `connector_settings_invalid`.
- `include_directory_roles` and `include_delegated_grants`: booleans, both off by default.

Clouds: Commercial uses `graph.microsoft.com` and `management.azure.com`. Government (US Gov L4)
uses `graph.microsoft.us` and `management.usgovcloudapi.net` and never calls a Commercial host.
DoD (L5) is not built.

## What the identity panel shows

Each run-as identity shows its kind, client id or resource id, whether it was declared, the
collection state and, when entitlements were read, a table with target, role or permission,
plane, access, source, last observed and end date.

| State | Meaning |
|---|---|
| collected | Every surface that is turned on was read completely. |
| partial | Some surfaces were read and some were not. The list is incomplete, not empty. |
| not collected | NeuroSphere does not know what the identity can access. This is not "no access". |
| collection failed | Same as not collected, after an error. |

Common reasons:

| Reason | Meaning |
|---|---|
| `surface_not_enabled` | A surface is switched off in the settings (the default for grants and directory roles). |
| `connector_credential_unavailable` | The worker has no usable managed identity token. |
| `identity_consent_missing` | Graph or ARM answered 401 or 403: consent or the Azure role is missing. |
| `rate_limited` | Graph or ARM throttled the run. Identities not reached stay not collected. |
| `identity_lookup_unsupported` | The identity was declared by resource id only; the lookup needs a client id. |
| `scope_expansion_truncated` | A scope covered more than 50 catalog entities; only the first 50 are shown. |
| `entitlements_truncated` | Paging or the per-identity bound stopped the read. |
| `candidates_truncated` | The catalog has more than 500 entities of a target type, so a grant may point past the ones compared. Nothing of that grant kind is ended. |

A role assignment at a subscription or resource group applies to every catalog entity whose
resource reference lies under that scope. Grants that point at something outside the catalog are
counted as "not in the catalog" and never create an entity. Targets in domains you cannot read are
left out of the table entirely.

When a complete run no longer sees an entitlement it was seeing, its end date is set. A partial,
throttled or failed run never ends anything.

## Access levels and unknown roles

Roles map to a plane (control or data) and an access level (read, write or admin) through
`packages/core/neurosphere_core/catalog/identity/data/role_access.yaml`. A role that is not in the
map shows as admin with "unmapped role", never as read. The Azure built-in Reader, Contributor and
Owner roles are not mapped yet (the built-in roles page was not fetched), so they show as admin
until the map is extended.

## Data-plane limits

Data-plane access granted outside Entra and Azure RBAC (storage account keys, SAS tokens, local
database users, API keys) is not visible to this connector. An identity can have more access than
the panel shows.

## Not built or OPEN

- A run against a real tenant (PRP-136). Paging sizes, throttling limits and some response field
  names are taken from the documentation and have not been checked live.
- Discovered run-as identities (from Foundry or the ARM resource identity block): not built.
- Key Vault secret credentials for the connector: not built.
- Mapping of Azure built-in Reader, Contributor and Owner roles.
