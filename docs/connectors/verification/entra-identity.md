# Verification: entra-identity

Connector kind `entra_identity` (PRP-118). Status date: 2026-12-18. The Microsoft Learn pages below
were fetched on that date by the PRP-118 orchestrator through the Learn MCP tool and the facts were
handed to the implementer in writing; the implementer had no Learn access. Nothing on this page
comes from memory. A fact that was not fetched is written `not fetched (OPEN)` and the connector
does not depend on it; a signal the documentation does not have is written `not found`.

Outcome of the design's unverified assumptions:

| Id | Assumption | Outcome |
|---|---|---|
| U-7 | Microsoft Graph exposes service principals, app role assignments and delegated permission grants to an admin-consented application, in both clouds | Resolved: documented in Graph v1.0 with application permissions; Government service roots documented (see Cloud availability). Sign-in logs and consent grants are PRP-126's and were not checked here. |
| U-8 | Azure role assignments are listable through ARM at authorized scopes | Resolved: documented ARM list API with `assignedTo()` and `principalId eq` filters at management group, subscription, resource group or resource scope. Resource Graph was not checked and is not used. |
| U-9 | Entra Agent ID is a documented identity type with an API | Resolved: `agentIdentity` is a documented service principal subtype in Graph v1.0. `identity_kind: entra_agent_id` is modelled; its entitlements come from the same service principal endpoints. |

## Source URLs and retrieval date

All retrieved 2026-12-18.

| Signal | Source |
|---|---|
| Graph national cloud service roots | https://learn.microsoft.com/graph/deployments |
| Service principal and application object (incl. managed identity) | https://learn.microsoft.com/graph/api/serviceprincipal-get?view=graph-rest-1.0 |
| App role assignments granted to a service principal | https://learn.microsoft.com/graph/api/serviceprincipal-list-approleassignments?view=graph-rest-1.0 |
| (not used) clients assigned to a service principal | https://learn.microsoft.com/graph/api/serviceprincipal-list-approleassignedto?view=graph-rest-1.0 |
| Delegated permission grants | https://learn.microsoft.com/graph/api/serviceprincipal-list-oauth2permissiongrants?view=graph-rest-1.0 |
| Directory role membership | https://learn.microsoft.com/graph/api/rbacapplication-list-roleassignments?view=graph-rest-1.0 |
| Entra Agent ID | https://learn.microsoft.com/graph/api/agentidentity-get?view=graph-rest-1.0 , https://learn.microsoft.com/graph/api/resources/agentid-platform-overview?view=graph-rest-1.0 , https://learn.microsoft.com/graph/api/agentidentity-update?view=graph-rest-1.0 |
| Azure role assignments (ARM) | https://learn.microsoft.com/azure/role-based-access-control/role-assignments-list-rest |
| Azure role assignment read permission | https://learn.microsoft.com/azure/role-based-access-control/role-assignments-list-portal (Prerequisites) |
| Azure Government ARM endpoint | https://learn.microsoft.com/azure/azure-government/compare-azure-government-global-azure#guidance-for-developers |
| Foundry agent identity | https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity , https://learn.microsoft.com/entra/agent-id/integrate-microsoft-foundry-agent |
| Built-in Azure roles (cited for `role_access.yaml`) | https://learn.microsoft.com/azure/role-based-access-control/built-in-roles (not fetched in this session: OPEN) |

## Endpoints or reports found

One row per signal. "Build" means the connector reads it; every read is for one in-scope identity
only, never a tenant-wide list of users, groups or service principals.

| Signal | Documented endpoint | Build |
|---|---|---|
| Service principal and application object | `GET /v1.0/servicePrincipals(appId='{appId}')` (also `GET /servicePrincipals/{id}`) | build: resolves a declared client id to its object id |
| Managed identity | Same endpoint: a managed identity is a service principal (servicePrincipalType value for managed identities: not fetched, OPEN) | build when a client id is declared; a managed identity declared by resource id only is `not_collected` (`identity_lookup_unsupported`) because the ARM `identity` block was not verified |
| App role assignments | `GET /v1.0/servicePrincipals/{id}/appRoleAssignments` | build |
| Delegated permission grants | `GET /v1.0/servicePrincipals/{id}/oauth2PermissionGrants` | build, only when the operator grants `Directory.Read.All` (setting `include_delegated_grants`, default off) |
| Directory role membership | `GET /v1.0/roleManagement/directory/roleAssignments?$filter=principalId eq '{objectId}'` (documented example 2) | build, only with setting `include_directory_roles` (default off) |
| Entra Agent ID | `GET /v1.0/servicePrincipals/{id}/microsoft.graph.agentIdentity` | modelled as `identity_kind: entra_agent_id`; its entitlements use the service principal endpoints above. The agentIdentity cast itself is not called (no field from it is used) |
| Azure role assignments | `GET https://{arm host}/{scope}/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&$filter=assignedTo('{objectId}')` for each scope in `arm_scopes` | build |
| Run-as discovery from Foundry | not found: no documented Foundry API field returning an agent's identity object id was found | do not build: run-as is declared only |
| Run-as discovery from ARM resource identity | the resource `identity` block (principalId, type, userAssignedIdentities) was not fetched (OPEN) | do not build: no `runs_as` edge is proposed from discovery |
| Resource Graph | not checked | not used |

Paging: the connector follows `@odata.nextLink` (Graph) and `nextLink` (ARM) only to hosts on its
allow-list, with a per-identity page cap and a per-run request cap.

## Permissions and admin roles

Least privilege as documented. Every Graph permission below is an application permission and needs
admin consent, which is an operator step in `docs/runbooks/agent-identity.md`; NeuroSphere never
requests or grants consent itself.

| Signal | Least-privileged permission (documented) | Higher alternatives (documented) | Admin consent |
|---|---|---|---|
| Service principal object | `Application.Read.All` | Application.ReadWrite.OwnedBy, Application.ReadWrite.All, Directory.Read.All | required |
| App role assignments | `Application.Read.All` | not listed in the facts | required |
| Delegated permission grants | `Directory.Read.All` | DelegatedPermissionGrant.ReadWrite.All, Directory.ReadWrite.All | required |
| Directory role membership | `RoleManagement.Read.Directory` | RoleManagement.Read.All, Directory.Read.All | required |
| Entra Agent ID | `AgentIdentity.Read.All` | Application.Read.All | required |
| Azure role assignments | `Microsoft.Authorization/roleAssignments/read` at each scope, for example the built-in Reader role | n/a | an Azure role assignment by the operator, not a Graph consent |

`Directory.Read.All` is much broader than `Application.Read.All`: it reads the whole directory.
It is needed only for delegated permission grants. The default configuration does not ask for it;
an operator who declines it leaves `include_delegated_grants` off and the identity reports the
`data` plane of delegated grants as not collected (`partial`), never as "no grants".

A service principal can read its own application and service principal without any permission
(documented on the Get servicePrincipal page); NeuroSphere does not rely on that.

## Licence or plan required

None stated: none of the Graph read pages above states a licence requirement. ARM role assignment
reads need no licence beyond the Azure role.

## Fields used

| Source | Fields read | Mapped to |
|---|---|---|
| servicePrincipal | `id` (object id) | lookup key for the assignment reads; never stored |
| appRoleAssignment | `appRoleId`, `resourceId` (field names as used by the repository's operator gate scripts `scripts/gates/entra_admin_mapping.py`; the list response schema was not quoted in the fetch: re-verify at the live run, OPEN) | `role_or_permission` = appRoleId, target hint = resource service principal object id |
| oauth2PermissionGrant | `resourceId`, `scope` (documented fields: id, clientId, consentType, principalId, resourceId, scope) | one entitlement per space-separated scope value; target hint = resourceId |
| unifiedRoleAssignment | `roleDefinitionId`, `directoryScopeId` (documented fields: id, principalId, resourceScope, directoryScopeId, roleDefinitionId) | `grant_kind: directory_role`, tenant scope |
| ARM roleAssignment | `properties.roleDefinitionId`, `properties.scope` (nesting under `properties` follows the ARM resource envelope; not quoted in the fetch: re-verify at the live run, OPEN) | role = last segment of roleDefinitionId, `scope_ref` = scope, target = catalog entities whose resource reference equals or lies under the scope |

No display name, user principal name, email or response body is stored, logged or audited.

## Latency and granularity

unknown: no documented replication delay was fetched. Granularity is one identity (service
principal); the connector reports `entitlement_collected_at` per identity, and unknown lag stays
unknown (never zero).

## Rate limits

not fetched (OPEN). The connector assumes the standard Graph and ARM behaviour of paging links and
a 429 with Retry-After only as a code path: a 429 stops the run with reason `rate_limited` (the
PRP-117 runner backs off), nothing is retried in a loop, and the identities not reached stay
`not_collected`. No numeric limit is claimed.

## Cloud availability

| Cloud | Graph host | ARM host | Status |
|---|---|---|---|
| Commercial | `graph.microsoft.com` | `management.azure.com` | built |
| Government (US Gov L4, GCC High) | `graph.microsoft.us` | `management.usgovcloudapi.net` | built; all list endpoints above are documented as available in US Gov L4 (app role assignments: documented for the `appRoleAssignedTo` sibling page, OPEN for `appRoleAssignments` itself; agentIdentity: documented for Update, OPEN for Get) |
| US Gov L5 (DoD) | `dod-graph.microsoft.us` | not fetched | not built: NeuroSphere's Government profile targets L4 |

Tokens for a national cloud are not interchangeable with global ones and the app registration is
made in that cloud's Entra. A Government deployment uses only the Government hosts; a config whose
cloud is not in the descriptor's clouds is refused `connector_cloud_unsupported`; nothing is copied
across clouds.

## Content fields present and dropped

None: these endpoints return directory and role metadata, not prompts, responses or message bodies.
Display names (`resourceDisplayName`, `principalDisplayName` and similar) are dropped unread.

## Degradation if absent

| Missing | Reason code | What the identity panel shows |
|---|---|---|
| No credential, or a credential kind other than `managed_identity` | `connector_credential_unavailable` | "entitlements not collected" with the reason; declared identities still show |
| Graph consent not granted (403 from Graph) | `identity_consent_missing` | same, per identity |
| ARM role missing at a scope (403 from ARM) | `identity_consent_missing` for that plane | `partial`: control plane not collected |
| 429 from either API | `rate_limited` | identities not reached stay `not_collected` |
| Managed identity declared by resource id only | `identity_lookup_unsupported` | `not_collected` |
| Delegated grants or directory roles switched off | `surface_not_enabled` | `partial` with the planes collected |

An identity never reached is `not_collected`, never "no entitlements". A truncated or failed run
changes no `valid_to`.

`key_vault_secret` credentials (a client secret for the client credentials flow) are not built:
the token endpoint for that flow was not part of the fetch (OPEN). Use a managed identity.

## Fixtures recorded

None recorded from a live tenant (the live read is OPEN for PRP-136). The tests use synthetic
fixtures under `connectors/reference/entra-identity/tests/fixtures/` written from the field lists
above, with obviously synthetic ids.
