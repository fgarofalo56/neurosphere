# Verification: purview

Connector kind `purview` (PRP-120). Status date: 2026-12-18. The Microsoft Learn pages below were
fetched on that date through the Learn MCP tool (by the orchestrator for the retirement and role
facts, and by the implementer for the Data Map REST pages). Nothing on this page comes from memory.
A fact that was not fetched is written `not fetched (OPEN)`; a signal the documentation does not
have is written `not found`. The connector depends on neither.

## Retirement notice (owner scope decision 2026-12-18)

Microsoft announced on 2026-11-12 that Microsoft Purview data governance (Data Map, Unified
Catalog, Workflows, classic Azure Purview) is retiring. New data governance accounts can no longer
be created; existing capabilities stay in maintenance mode until end of support on **2027-11-12**.
Purview data security and compliance (Information Protection, sensitivity labels, DLP) is not
retiring. Microsoft points data governance to Microsoft Fabric and the OneLake catalog.

Consequences for this connector: it is thin, read-only and for existing accounts only. Every
surface that names Purview (descriptor, coverage page, runbook, admin banner) says "retiring" and
shows the 2027-11-12 date. The cloud-neutral label model, mapping and precedence are built to take
a Fabric OneLake catalog connector (issue 585) and Unity Catalog (PRP-121) through the same
`ExternalLabel` and `LabelMapping` contracts.

Outcome of the design's unverified assumption U-10 (read half):

| Id | Assumption | Outcome |
|---|---|---|
| U-10 | Purview has documented APIs for asset classifications, sensitivity labels and lineage; availability in Government | Partly resolved. Asset search with `classification` and `label` fields, classifications per entity and lineage per entity are documented (Data Map data plane REST, API version 2023-09-01). The Atlas attribute or search field that carries a **sensitivity label** was not found (OPEN): the search `label` field is documented only as "the labels of the asset". Sensitivity labels on Data Map assets are a preview feature and are not supported in Azure Government. |

## Source URLs and retrieval date

All retrieved 2026-12-18.

| Signal | Source |
|---|---|
| Retirement announcement | https://learn.microsoft.com/partner-center/announcements/2026-november#update-on-the-microsoft-data-governance-strategy ; banner on https://learn.microsoft.com/purview/data-map |
| Asset search (Discovery - Query) | https://learn.microsoft.com/rest/api/purview/datamapdataplane/discovery/query |
| Classifications of one entity | https://learn.microsoft.com/rest/api/purview/datamapdataplane/entity/get-classifications |
| Lineage of one entity | https://learn.microsoft.com/rest/api/purview/datamapdataplane/lineage/get ; https://learn.microsoft.com/purview/data-gov-api-create-lineage-relationships |
| Entity by unique attribute (qualifiedName), read | https://learn.microsoft.com/dotnet/api/azure.analytics.purview.datamap.entity.getbyuniqueattribute?view=azure-dotnet-preview (not used by the connector) |
| Data plane authentication and token resource | https://learn.microsoft.com/purview/data-gov-api-rest-data-plane |
| Data plane roles (Data Reader) | https://learn.microsoft.com/purview/legacy/tutorial-metadata-policy-collections-apis#get-all-metadata-roles |
| Sensitivity labels on Data Map assets (preview) | https://learn.microsoft.com/purview/data-map-sensitivity-labels , https://learn.microsoft.com/purview/data-map-sensitivity-labels-apply , https://learn.microsoft.com/purview/data-map-sensitivity-labels-faq |
| Government availability | https://learn.microsoft.com/purview/legacy/classic-feature-availability#azure-government |
| Account endpoint hosts per cloud | https://learn.microsoft.com/purview/data-map-integration-runtime-self-hosted#networking-requirements |

## Endpoints or reports found

`{endpoint}` is `https://{account}.purview.azure.com` (classic account endpoint). The path prefix
`/datamap/api` is the one the REST reference pages use. The new-portal host
`api.purview-service.microsoft.com` is documented for GraphQL only; the connector does not use it.

| Signal | Documented endpoint | Build |
|---|---|---|
| Asset listing with classifications and labels | `POST {endpoint}/datamap/api/search/query?api-version=2023-09-01`, body `limit` (max 1000), `continuationToken`, optional `filter` `{"collectionId": "<collection>"}`; result fields `id` (GUID), `qualifiedName`, `name`, `entityType`, `classification` (string array), `label` (string array) | build |
| Classifications of one entity | `GET {endpoint}/datamap/api/atlas/v2/entity/guid/{guid}/classifications` (200 `list` of `typeName`, `entityGuid`) | not used: the search result already carries `classification` |
| Asset lineage | `GET {endpoint}/datamap/api/atlas/v2/lineage/{guid}?direction=BOTH&depth={n}` (200: `guidEntityMap`, `relations` of `fromEntityId` and `toEntityId`) | build, only with setting `read_lineage` (default off). The signal is verified, so reason `lineage_read_unverified` is not used |
| Sensitivity label on an asset | not found: no documented Atlas attribute name or search field for the applied sensitivity label | do not build: `label_kind: sensitivity_label` is never produced; labels stay "not connected" with reason `sensitivity_label_field_unverified` |
| Data Map `label` field of the search result | documented as "the labels of the asset" | build as `label_kind: tag` (a Data Map asset label, not a sensitivity label) |
| Label and classification definitions | not fetched (OPEN) | do not build |
| Write calls (create entity, relationship, labels) | documented, never called | not built; a static test fails the build if a write verb appears |

Paging: `continuationToken` until absent, at most 5 pages of up to 1000 assets per run; a run that
stops at the cap is `truncated` and ends nothing. Lineage is read for matched assets only, at most
200 assets per run, depth 3.

Asset identifier used for matching: the search result `qualifiedName`. Its format per asset type
(for example blob path or SQL table) was not fetched (OPEN). NeuroSphere normalises it
(`normalise_asset_ref`: scheme and host lower-cased, trailing slash removed, no query) and compares
it with the normalised `resource_ref` of in-scope grounding sources, exact match only, never by
display name. An asset whose `qualifiedName` does not equal a `resource_ref` is counted unmatched.

## Permissions and admin roles

The data plane uses Purview collection roles, not Azure IAM. The only role requested is the
built-in **Data Reader** (`purviewmetadatarole_builtin_purview-reader`): read access to all
metadata, including classifications, sensitivity labels and assets in a collection, except scan
bindings. It is assigned on the root collection or on a sub-collection (the API is scoped to the
collection) by a Collection Admin of the account. NeuroSphere never requests Data Curator
(read and write) and never assigns roles. Token resource: `https://purview.azure.net/.default`.
The new portal uses role groups instead of collections; its read-only equivalent was not confirmed
(OPEN).

## Licence or plan required

An existing Microsoft Purview account (classic data governance). New accounts cannot be created
after the 2026-11-12 announcement. Sensitivity labels on Data Map assets are a preview feature with
pay-as-you-go billing, auto-labelling only, for files and schematized assets; the connector does
not read them (field not found). Licence for the search API itself: not fetched (OPEN).

## Fields used

| Vendor field | Used for |
|---|---|
| search `id` | GUID, used only to read lineage and to pair lineage ends with matched assets |
| search `qualifiedName` | matching key against `resource_ref` (normalised) |
| search `classification[]` | `ExternalLabel` with `label_kind: classification`, `label_id` and `label_name` = the classification type name |
| search `label[]` | `ExternalLabel` with `label_kind: tag` |
| lineage `relations[].fromEntityId`, `toEntityId` | lineage between matched assets, collapsed across unmatched process nodes |

Fields not listed are not read. Descriptions, owners, terms and contacts are never stored.

## Latency and granularity

Latency of classifications and labels after a scan: not fetched (OPEN), so freshness is the time of
the last successful run, never zero. Granularity: asset level.

## Rate limits

Documented quotas and `Retry-After` behaviour for the Data Map data plane: not fetched (OPEN). The
connector treats HTTP 429 as a stop, returns reason `rate_limited` and the runner backs off; it
caps pages and requests per run and never retries inside a run.

## Cloud availability

| Cloud | Classifications | Lineage | Sensitivity labels | Connector |
|---|---|---|---|---|
| Commercial | supported | supported | preview, field not found | built, supported |
| Government (US Gov Virginia only) | supported | supported (Synapse pipeline lineage not supported) | not supported in Government | not enabled: the account host form `{account}.purview.azure.us` is documented, but the Government token audience was not found (OPEN) |

A Government deployment therefore refuses the connector config (`connector_cloud_unsupported`),
calls nothing and never falls back to the Commercial host. The label model records
"labels not supported in Government" for the `purview` system on Government deployments; it never
reports "connected" or fakes a label. The descriptor lists only `commercial`.

## Content fields present and dropped

Present in vendor responses: names, descriptions, owners, contacts, glossary terms, classification
and label names, qualified names. Dropped before anything is stored: everything except the fields
in "Fields used". Asset content is never read. Label and classification names are customer
metadata, kept out of logs, statuses and audit records (ids and counts only).

## Degradation if absent

| Condition | Result |
|---|---|
| No config, credential or role (HTTP 401 or 403) | run reason `purview_consent_missing`; labels "not connected"; effective sensitivity is NeuroSphere's own value |
| Account or collection not found (404) | reason `purview_not_found` |
| Rate limited (429) | reason `rate_limited`, runner backs off |
| Run stopped at a page or request cap | `truncated`: labels already stored stay, nothing is removed, coverage `partial` |
| Sensitivity label field | always "not connected", reason `sensitivity_label_field_unverified` |
| Government | config refused, labels "not supported in Government" |
| Lineage unreadable | edges are neither added nor ended |
| Empty listing | never treated as complete (a role that sees nothing looks the same), so nothing is removed |

Coverage is reported as unknown, never zero.

## Fixtures recorded

none recorded: synthetic responses only (inline in `connectors/reference/purview/tests/purview_tests/purview_fakes.py`),
written from the documented response shapes above. No live read ran. The live read in an approved
Commercial account is OPEN for PRP-136 (needs `NS_LIVE_APPROVED=1`, operator approval and the Data
Reader role granted by the operator).

## Lineage write

Added by PRP-121 (2026-12-19). Decision: **do not build.** Microsoft Purview data governance is
retiring (announced 2026-11-12; no new accounts can be created; end of support 2027-11-12), so the
owner decided on 2026-12-18 that NeuroSphere builds no Purview write connector, whatever the API
offers. Source:
https://learn.microsoft.com/partner-center/announcements/2026-november#update-on-the-microsoft-data-governance-strategy
(retrieved 2026-12-18). The custom lineage page
(https://learn.microsoft.com/purview/data-gov-api-create-lineage-relationships) is listed above as a
lineage source; its create, read-back and delete calls were not evaluated further because of the
retirement.

| Signal | Endpoint | Least privilege (write) | Decision |
|---|---|---|---|
| Custom lineage create | not evaluated (retiring) | n/a | do not build |
| Custom lineage read-back | not evaluated (retiring) | n/a | do not build |
| Custom lineage delete | not evaluated (retiring) | n/a | do not build |
| Government | not evaluated (retiring; the read connector is already Commercial only) | n/a | do not build |

Consequences: `ACTION_CONNECTORS` routes target entity type `purview_lineage` to the manifest name
`purview-lineage-push`, which no code registers, so a `lineage_push` intent for Purview is drafted
as advisory ("no supported write connector") and nothing is written. The labels page says
"push-back not available for purview: retiring (end of support 2027-11-12)". Fabric lineage push
belongs to the Fabric catalog work (issue #585), not to this connector.
