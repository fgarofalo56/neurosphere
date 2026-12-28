# Verification: entra-shadow-ai

Connector kind `entra_shadow_ai` (PRP-126). Status date: 2026-12-19. The Microsoft Learn pages below
were fetched on 2026-12-19, by the PRP-126 orchestrator (sign-ins, grants, cloud-app discovery,
retention) and by the implementer (the known-application sources), both through the Learn MCP tool.
Nothing on this page comes from memory. A fact that was not fetched is written `not fetched (OPEN)`
and the connector does not depend on it; a signal the documentation does not have is written
`not found`.

Outcome of the design's unverified assumptions:

| Id | Assumption | Outcome |
|---|---|---|
| U-7 (rest) | Microsoft Graph exposes sign-in logs and consent grants to an admin-consented application, in both clouds | Resolved: both are documented in Graph v1.0 with application permissions, in Global and US Government L4 and L5. Service principals and grants per principal were already verified by PRP-118 (`entra-identity.md`). |
| U-17 | Cloud-app discovery data is exportable through a documented API | Documented, but only on Microsoft Graph beta, which Microsoft says is not supported in production. Decision (orchestrator, 2026-12-19): apply the PRP's own fallback, "Identity source only". The source is `not_built`; follow-up issue to build it once the API reaches v1.0. No client for the beta endpoints exists in this package. |

## Source URLs and retrieval date

All retrieved 2026-12-19.

| Signal | Source |
|---|---|
| Sign-in records (list signIns) | https://learn.microsoft.com/graph/api/signin-list?view=graph-rest-1.0 |
| Sign-in retention by licence | https://learn.microsoft.com/entra/identity/monitoring-health/reference-reports-data-retention |
| Consent and delegated permission grants (list) | https://learn.microsoft.com/graph/api/oauth2permissiongrant-list?view=graph-rest-1.0 |
| Grants of one service principal (as PRP-118 verified it, 2026-12-18) | https://learn.microsoft.com/graph/api/serviceprincipal-list-oauth2permissiongrants?view=graph-rest-1.0 |
| Service principal by application id (as PRP-118 verified it, 2026-12-18) | https://learn.microsoft.com/graph/api/serviceprincipal-get?view=graph-rest-1.0 |
| Graph national cloud service roots (as PRP-118 verified them, 2026-12-18) | https://learn.microsoft.com/graph/deployments |
| Cloud-app discovery (Defender for Cloud Apps through Graph beta) | https://learn.microsoft.com/defender-cloud-apps/discovered-apps-api-graph , https://learn.microsoft.com/graph/api/security-cloudappdiscoveryreport-aggregatedappsdetails?view=graph-rest-beta , https://learn.microsoft.com/graph/api/resources/security-discoveredcloudappdetail?view=graph-rest-beta |
| Known application: Security Copilot Portal (`bb5ffd56-39eb-458c-a53a-775ba21277da`) | https://learn.microsoft.com/entra/identity/conditional-access/troubleshoot-security-copilot-policies |
| Known application: ChatGridAI (`6fb92fef-2b39-4b77-99ff-5fb561616cd5`) | https://learn.microsoft.com/microsoft-365-app-certification/azure/6fb92fef-2b39-4b77-99ff-5fb561616cd5 |
| Known application: Youkeeps AI Personal Assistant (`fadf9244-dbd5-4bf7-be0d-e99dc624b379`) | https://learn.microsoft.com/microsoft-365-app-certification/azure/fadf9244-dbd5-4bf7-be0d-e99dc624b379 |

Application catalogue or well-known-application metadata: `not found` as an API. The known list
(`known_ai_apps.yaml`) is written by hand from the three pages above, each entry with its URL and
retrieval date. Vendor pages documenting the Entra application id of other AI assistants (for
example ChatGPT, Claude, Gemini) were `not found`: those applications are left out rather than
guessed. Customers add them with the `known_apps_add` setting from the ids their own sign-in logs
show.

## Endpoints or reports found

| Signal | Documented endpoint | Build |
|---|---|---|
| Sign-in records | `GET /v1.0/auditLogs/signIns` with `$filter=createdDateTime ge {start} and createdDateTime le {end}` | build: one UTC day per request series |
| Consent and delegated permission grants | `GET /v1.0/oauth2PermissionGrants` (tenant-wide list, `$filter` with `eq` on `clientId`) | not used: the per-principal form below reads only the known applications |
| Grants of one known application | `GET /v1.0/servicePrincipals(appId='{appId}')`, then `GET /v1.0/servicePrincipals/{id}/oauth2PermissionGrants` | build |
| Application catalogue | not found | not built |
| Cloud-app discovery streams | `GET /beta/security/dataDiscovery/cloudAppDiscovery/uploadedStreams` (Graph beta, preview) | not built (beta) |
| Cloud-app discovery aggregates | `GET /beta/security/dataDiscovery/cloudAppDiscovery/uploadedStreams/{streamId}/microsoft.graph.security.aggregatedAppsDetails(period=duration'P30D')`, `period` 7, 30 or 90 days, `$select`, `$filter`, `$skip`, `$top` | not built (beta) |
| Global Secure Access "Shadow AI discovery" and "Generative AI Insights" | no API verified; they log prompt content through TLS inspection | not used, never ingested |

Paging (sign-ins): the maximum and default page size is 1,000, results come newest first and page
by `@odata.nextLink` (`$skiptoken`). The documentation says to apply a `createdDateTime` range
filter to avoid a request timeout; the connector always does. It follows `@odata.nextLink` only to
the host of the first request, with a cap of 50 pages per day, and treats a day over the cap as a
recorded gap.

Never called: any create, update or delete of a grant, consent revocation, conditional access, and
the cloud-app discovery `/users`, `/ipAddresses` and `/devices` relationships.

URL templates in the code (`hosts.py`), each built from the cloud's own Graph host:

- `https://{host}/v1.0/auditLogs/signIns`
- `https://{host}/v1.0/servicePrincipals(appId=` followed by the quoted application id and `)`
- `https://{host}/v1.0/servicePrincipals/{object_id}/oauth2PermissionGrants`
- token scope `https://{host}/.default`, that is `https://graph.microsoft.com/.default` and `https://graph.microsoft.us/.default`

## Permissions and admin roles

Least privilege as documented. Both are application permissions that need admin consent, granted by
the operator to a read-only application they create; NeuroSphere never requests or grants consent.

| Signal | Least-privileged permission (documented) | Admin consent |
|---|---|---|
| Sign-in records | `AuditLog.Read.All` | required |
| Grants and the service principal lookup | `Directory.Read.All` | required |
| Cloud-app discovery (not built) | `CloudApp-Discovery.Read.All` | required |

The sign-in field `appliedConditionalAccessPolicies` is omitted unless the app also holds
`Policy.Read.All` or `Policy.Read.ConditionalAccess`; the connector does not need the field and does
not ask for either permission. No write permission is needed or accepted.

## Licence or plan required

Sign-in logs: available on Microsoft Entra ID Free (licensing page). Retention is 7 days on Free and
30 days on P1 and P2; "only sign-in events that occurred within the Microsoft Entra ID default
retention period are available", and upgrading does not recover expired data. The connector never
reads further back than 6 days, a day inside the Free window, whatever the licence.

Grants: none stated.

Cloud-app discovery (not built): needs cloud app data streaming into Microsoft Defender for Cloud
Apps (Cloud Discovery set up); the licence is not stated on the fetched pages (OPEN).

## Fields used

| Source | Fields read | Mapped to |
|---|---|---|
| signIn | `appId` | known-list match; the report feature `app-<appId>` |
| signIn | `createdDateTime` | the UTC day |
| signIn | `status.errorCode` | only `0` (success) is counted |
| signIn | `userId` | hashed with a key that exists for one run only, to count distinct people; never stored |
| oauth2PermissionGrant | `consentType` | `AllPrincipals` = admin grant, `Principal` = user grant |
| oauth2PermissionGrant | `principalId` | hashed per run like `userId`, to count distinct consenting people; never stored |
| servicePrincipal | `id` | path segment of the grant list (GUID only); never stored |

Usable but not read: `appDisplayName`, `resourceId`, `resourceDisplayName` (the known list names the
application). Person-identifying fields present in the sign-in payload: `userId`,
`userPrincipalName`, `userDisplayName`, `ipAddress`, `location`, `deviceDetail`. Only `userId` is
read, and only inside the parse step; the others are never modelled. In grants, `principalId` is a
person when `consentType` is `Principal`.

What is stored, per known application and UTC day (`UsageReport`, `source_system` `other`,
`per_user_available` false): `active_users`, `sign_ins`, `consent_grants_admin`,
`consent_grants_user`. A group of 1 to `min_users_reported` - 1 people (default 5, floor 2) is
stored only as "fewer than N" (`suppressed_below`), with its sign-in count withheld.

## Latency and granularity

Latency: `not fetched (OPEN)`. The connector reads a UTC day only 6 hours after it ended; that
margin is a product choice, not a documented figure, and unknown lag stays unknown (never zero).

Granularity: per sign-in event in the source; stored per known application and UTC day, tenant
level. Grants: current state, read as one snapshot per run. Grant replication delays happen for
recently changed grants (documented).

Coverage: the v1.0 sign-in list covers interactive sign-ins and successful federated sign-ins only.
Non-interactive and service principal sign-ins are not included and are not claimed.

## Rate limits

`not fetched (OPEN)`: no numeric limit is claimed. A 429 stops the run with reason `rate_limited`
(the PRP-117 runner backs off); nothing is retried in a loop. The connector caps a run at 400
requests, 6 days and 50 sign-in pages per day.

## Cloud availability

| Cloud | Graph host | Sign-ins | Grants | Cloud-app discovery | Status |
|---|---|---|---|---|---|
| Commercial | `graph.microsoft.com` | documented | documented | beta only | built (identity sources) |
| Government, US Gov L4 (GCC High) | `graph.microsoft.us` | documented | documented | beta only | built (identity sources) |
| US Gov L5 (DoD) | `dod-graph.microsoft.us` | documented | documented | beta only | not built: NeuroSphere's Government profile targets L4 |
| China | not used | documented | documented | not available | not a NeuroSphere cloud |

A Government deployment uses only `graph.microsoft.us` and its own token scope. A config whose
domain is neither cloud is refused `connector_cloud_unsupported`; nothing is rerouted to the
Commercial host and no data crosses clouds.

## Content fields present and dropped

No prompt, response or message body exists in these payloads. What is dropped is person data: the
sign-in person fields listed under Fields used are never modelled, `userId` and grant `principalId`
become run-keyed hashes inside the parse step and are discarded with the run. An output guard
rejects any report holding an unknown key, an email-, UPN- or URL-shaped string, or a GUID outside
an `app-` feature.

## Degradation if absent

| Missing | Reason code | Coverage shown |
|---|---|---|
| No credential, or a credential kind other than `managed_identity`, or a refused token | `connector_credential_unavailable` | nothing collected |
| `AuditLog.Read.All` not consented (403) | `identity_consent_missing` | the run stops before the day; watermark unchanged; nothing stored is overwritten |
| `Directory.Read.All` not consented, or any grant read fails | `consent_grants_unreadable` | grant counts null (not collected), never 0 |
| A day over the page cap | `sign_ins_day_truncated` | that day is stored with null sign-in counts (unknown, never partial) |
| A resume point older than the 6-day lookback | `retention_gap` | the days in between are not read |
| Sign-ins switched off | none | the sign-in resume point does not move; one consent snapshot per run |
| 429 | `rate_limited` | the run stops; the watermark stays at the last whole day |
| Both sources switched off | `no_source_enabled` | nothing collected |
| Malformed settings | `connector_settings_invalid` | nothing collected |
| A known application with no service principal in the tenant (404) | none | 0 grants: there is nothing to consent to |
| Cloud-app discovery | not built | always `not_collected`; coverage is always partial |

A tenant without sign-in data, a failed read or a retention cut-off never produces "no shadow AI":
the rule emits nothing from an absent source and says `not_collected`, with no estimate.

## Fixtures recorded

None recorded from a live tenant. The tests use synthetic payloads built in
`connectors/reference/entra-shadow-ai/tests/esa_tests/esa_fakes.py` from the documented field names,
including a payload full of synthetic identities (names, UPNs, emails, IP addresses, device names)
used by the negative tests. The live read is OPEN and handed to PRP-136.
