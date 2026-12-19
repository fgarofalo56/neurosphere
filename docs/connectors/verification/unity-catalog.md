# Verification: unity-catalog

Connector kind `unity_catalog` (PRP-121). Status date: 2026-12-19. The facts below come from
Microsoft Learn pages fetched on 2026-12-18 by the orchestrator (Learn MCP tool) and on 2026-12-19
by the implementer (Learn MCP tool). Nothing on this page comes from memory. A fact that was not
fetched is written `not fetched (OPEN)`; a signal the documentation does not have is written
`not found`. Databricks REST reference pages live on docs.databricks.com, which was not fetched:
every REST path that only that site documents is OPEN.

Outcome of the design's unverified assumption U-11:

| Id | Assumption | Outcome |
|---|---|---|
| U-11 | Unity Catalog exposes tags, classifications and table lineage through documented APIs or system tables, and accepts external lineage | Read half resolved: table and column tags (information schema), governed tag keys and table lineage (system tables) are documented; classifications are the system governed tags `class.*`. Write half partly resolved: external metadata and external lineage create, list and delete are documented as Databricks CLI commands (Public Preview), but their REST paths and request fields are documented only on docs.databricks.com (OPEN), so the push target stays disabled. |

Owner scope decision 2026-12-18: Unity Catalog only. The Purview push target is do-not-build
(Purview data governance is retiring, end of support 2027-11-12; see `purview.md`, "Lineage
write"). Fabric lineage push belongs to the Fabric catalog work in issue #585.

## Source URLs and retrieval date

| Signal | Source | Retrieved |
|---|---|---|
| Column tags | https://learn.microsoft.com/azure/databricks/sql/language-manual/information-schema/column_tags | 2026-12-18 |
| Table tags | https://learn.microsoft.com/azure/databricks/sql/language-manual/information-schema/table_tags | 2026-12-19 |
| Governed tags (keys, policy, limits) | https://learn.microsoft.com/azure/databricks/admin/governed-tags/ , https://learn.microsoft.com/azure/databricks/admin/system-tables/governed-tags | 2026-12-18, 2026-12-19 |
| Data classification (`class.*` system tags) | https://learn.microsoft.com/azure/databricks/data-governance/unity-catalog/data-classification | 2026-12-18 |
| Table lineage system table | https://learn.microsoft.com/azure/databricks/admin/system-tables/lineage , https://learn.microsoft.com/azure/databricks/data-governance/unity-catalog/data-lineage#retention | 2026-12-18 |
| System table access grants | https://learn.microsoft.com/azure/databricks/admin/system-tables/#grant-access-to-system-tables | 2026-12-18 |
| Statement Execution API (SQL over REST) | https://learn.microsoft.com/azure/databricks/dev-tools/sql-execution-tutorial | 2026-12-19 |
| Entra token resource for Azure Databricks | https://learn.microsoft.com/azure/databricks/dev-tools/auth/aad-token-manual#get-tokens-for-service-principals , https://learn.microsoft.com/azure/databricks/dev-tools/auth/azure-mi | 2026-12-19 |
| Object names (lowercase, forbidden characters) | https://learn.microsoft.com/azure/databricks/sql/language-manual/sql-ref-names , https://learn.microsoft.com/azure/databricks/data-governance/unity-catalog/requirements | 2026-12-19 |
| External lineage (model, privileges, limits) | https://learn.microsoft.com/azure/databricks/data-governance/unity-catalog/external-lineage | 2026-12-18 |
| External lineage CLI (create, list, update, delete) | https://learn.microsoft.com/azure/databricks/dev-tools/cli/reference/external-lineage-commands | 2026-12-18, 2026-12-19 |
| External metadata CLI (create, get, list, update, delete) | https://learn.microsoft.com/azure/databricks/dev-tools/cli/reference/external-metadata-commands | 2026-12-19 |
| External lineage release status (Public Preview) | https://learn.microsoft.com/azure/databricks/release-notes/product/2025/june | 2026-12-18 |
| Government availability | https://learn.microsoft.com/azure/databricks/resources/feature-region-support , https://learn.microsoft.com/azure/databricks/security/privacy/gov-cloud | 2026-12-18 |
| External Metadata and External Lineage REST reference | https://docs.databricks.com/api/workspace/externalmetadata , https://docs.databricks.com/api/workspace/externallineage | not fetched (OPEN) |

## Endpoints or reports found

Transport for every read: the Statement Execution API, `POST https://{workspace_host}/api/2.0/sql/statements`
with `warehouse_id`, `statement`, `parameters` (named `:name` parameters), `wait_timeout`
(5 to 50 seconds), `on_wait_timeout: CANCEL`, `format: JSON_ARRAY`, `disposition: INLINE`
(results above 25 MiB fail inline) and `row_limit` (the response sets `truncated` when the
result is larger). The tutorial shows `GET /api/2.0/sql/statements/{statement_id}` for status and
a `PENDING` state when the wait times out. The response fields the connector reads
(`status.state`, `manifest.truncated`, `result.data_array`, `result.next_chunk_internal_link`) are
those the tutorial shows; the complete response schema is on docs.databricks.com (OPEN). Which
SQL interface a customer prefers (warehouse plus this API, or an SDK) is OPEN-to-verify at the
live run; no SDK dependency is added.

Every statement is a fixed constant in `neurosphere_connector_unity_catalog/queries.py` with a
column allowlist; only the catalog name is a bound parameter. No SQL is generated.

| Signal | Documented source | Build (read) |
|---|---|---|
| Table tags | `system.information_schema.table_tags` (`catalog_name`, `schema_name`, `table_name`, `tag_name`, `tag_value`) | build |
| Column tags | `system.information_schema.column_tags` (`catalog_name`, `schema_name`, `table_name`, `column_name`, `tag_name`, `tag_value`) | build (rolled up to the table) |
| Governed tag keys | `system.tags.governed_tags` (`tag_key`, `deleted_at`; Beta) | build: decides which tags are kept |
| Classifications | system governed tags `class.*` written by Data Classification (for example `class.email_address`) | build, as `classification` labels |
| Classification results table | `system.data_classification.results` (Public Preview) | not used: the `class.*` tags carry the same signal |
| Table lineage | `system.access.table_lineage` (`source_table_full_name`, `target_table_full_name`, `event_time`) | build, only with setting `read_lineage` |
| Column lineage | `system.access.column_lineage` | not built (asset level only) |
| Deprecated schemas `system.lineage`, `system.operational_data` | documented as deprecated and empty | never used |

Lineage push (write) signals, per operation:

| Operation | Documented as | REST path | Build (write) |
|---|---|---|---|
| Create external metadata object (the agent) | CLI `external-metadata create-external-metadata NAME SYSTEM_TYPE ENTITY_TYPE` | not fetched (OPEN) | connector built against a transport port; no HTTP transport shipped |
| Create relationship | CLI `external-lineage create-external-lineage-relationship SOURCE TARGET` | not fetched (OPEN) | as above |
| Read back relationships | CLI `external-lineage list-external-lineage-relationships --json '{"object": ..., "direction": "UPSTREAM" or "DOWNSTREAM"}'` | not fetched (OPEN) | as above |
| Read back the object | CLI `external-metadata get-external-metadata NAME` | not fetched (OPEN) | as above |
| Delete relationship | CLI `external-lineage delete-external-lineage-relationship --json '{"source": ..., "target": ...}'` | not fetched (OPEN) | as above |
| Delete external metadata object | CLI `external-metadata delete-external-metadata NAME` | not fetched (OPEN) | as above |
| Read back from system tables | not possible: external lineage is not recorded in `system.access.table_lineage` or `column_lineage` | n/a | never used |

Build / do-not-build per target:

| Target | Create | Read-back | Delete | Decision |
|---|---|---|---|---|
| Unity Catalog (`unity_lineage`) | documented (CLI) | documented (CLI list) | documented (CLI) | connector, dry run and executor wiring built and tested against fakes; NOT registered: the REST paths and request fields are OPEN, so `build_lineage_push_targets` registers nothing (reason `unity_lineage_rest_unverified`) and intents stay advisory |
| Unity Catalog in Government | not supported | not supported | not supported | not_built (`unity_catalog_not_supported_in_government`) |
| Purview (`purview_lineage`) | n/a | n/a | n/a | do not build: retiring, end of support 2027-11-12 (owner decision 2026-12-18) |
| Fabric | n/a | n/a | n/a | out of scope here: issue #585 |

Identifier format: a Unity table is the three-level name `catalog.schema.table`. Unity Catalog
stores object names in lowercase; names have at most 255 characters and never contain a period,
space, forward slash or an ASCII control character. Normalisation rule (registered in
`normalise.py` for system `unity_catalog`): strip surrounding backticks from each part, require
exactly three non-empty parts that satisfy those rules, lower-case. Anything else is refused and
never matched. A grounding source matches a Unity table only when its `resource_ref` normalises to
the same three-level name.

Tag normalisation (decided in item 1): a tag whose key starts with `class.` becomes a
`classification` label (`label_id` = the tag key). Any other tag whose key is a current governed
tag (`deleted_at IS NULL`) becomes a `tag` label with `label_id` `key=value` (or `key` when the
value is empty). Ungoverned tags are ignored: their keys are free text without a tag policy. When
the governed tag table cannot be read (it is Beta), only `class.*` tags are kept and the run is
marked incomplete, so nothing is removed. Column tags count for their table.

## Permissions and admin roles

Read identity (the connector's managed identity, added to the workspace as a service principal):

* `USE CATALOG` on `system`, `USE SCHEMA` and `SELECT` on the system schemas `access` and `tags`
  (granted by an admin who is both metastore admin and account admin; metastore on privilege model
  1.0). `data_classification` is not needed because the connector does not read its results table.
* `BROWSE` on each catalog listed in the `catalogs` setting (lineage viewing needs at least
  `BROWSE`; information schema rows show only objects the principal can access).
* `CAN USE` on the SQL warehouse named by `warehouse_id`: the exact warehouse permission name was
  not fetched (OPEN).

Write identity for a future push (a separate principal; the read identity never holds these):

* `CREATE EXTERNAL METADATA` on the metastore (to create the agent objects).
* `MODIFY` on each external metadata object it creates (the creator owns it; deleting needs owner,
  metastore admin or `MANAGE`).
* For a `reads` edge (table upstream of the agent): read on the table, for example `SELECT`.
* For a `writes` edge (agent upstream of the table): `MODIFY` on the table. This is a BROAD grant:
  `MODIFY` lets the principal change the table's data, not only its lineage. The runbook tells the
  operator to grant it only on the tables that appear in an approved export.
* A created external metadata object grants `BROWSE` to all account users by default.

Authentication: Microsoft Entra token for the Azure Databricks resource
`2ff814a6-3304-4ab8-85cb-cd0e6f879c1d` (scope `<resource>/.default`), acquired by the runner's
token broker from the managed identity. Never a personal access token, never a stored secret.

## Licence or plan required

A Unity Catalog enabled Azure Databricks workspace with a SQL warehouse (Databricks SQL). System
tables require the metastore on privilege model 1.0. `system.tags.governed_tags` is Beta, Data
Classification and its results table are Public Preview, external lineage is Public Preview
(announced 2025-06-27). Pricing tier needed for each: not fetched (OPEN).

## Fields used

| Vendor field | Used for |
|---|---|
| `table_tags`: `catalog_name`, `schema_name`, `table_name`, `tag_name`, `tag_value` | table label |
| `column_tags`: `catalog_name`, `schema_name`, `table_name`, `tag_name`, `tag_value` | label of the column's table (`column_name` is selected only to keep the documented row shape and is dropped) |
| `governed_tags`: `tag_key` (where `deleted_at IS NULL`) | which tag keys are governed |
| `table_lineage`: `source_table_full_name`, `target_table_full_name` | lineage between matched tables (`event_time` only bounds the window to the last 30 days) |
| statement response: `status.state`, `manifest.truncated`, `result.data_array`, `result.next_chunk_internal_link` | paging and completeness |

Not read: `entity_metadata`, `created_by`, `entity_id`, paths, column lineage, descriptions,
owners, data. New columns may be added to system tables at any time; rows are read by position of
the fixed select list, so an added column changes nothing.

## Latency and granularity

Tags and governed tags: current snapshot at query time. Lineage: system tables are regional and
keep a rolling window (395 days; the reference table lists 365 days of free retention); the
connector reads the last 30 days. Lineage latency after a job runs: not fetched (OPEN).
Granularity: table level. Freshness shown is the time of the last successful run.

## Rate limits

Statement Execution API: results above 25 MiB fail inline, `wait_timeout` 5 to 50 seconds, and
`row_limit` truncates. Request rate limits: not fetched (OPEN). The connector treats HTTP 429 as a
stop (reason `rate_limited`, the runner backs off), uses `row_limit` 5000 per statement, at most
8 catalogs and 40 requests per run, follows at most 4 result chunks per statement, and never
retries in a run. External lineage limits (write side): 10,000 external metadata objects and
100,000 relationships per metastore; an export is at most 500 edges.

## Cloud availability

| Cloud | Read connector | Lineage push |
|---|---|---|
| Commercial (`*.azuredatabricks.net`) | built, supported | built against fakes, not registered (REST paths OPEN) |
| Government (`usgovva`, `usgovaz`) | not_built: existing Government regions "do not support Databricks SQL or Unity Catalog"; the new Azure Government environment is Beta, opt-in, no CUI (hosts `adb-<id>.<n>.usgov.databricks.azure.us`) | not_built |

A Government deployment refuses the config (`connector_cloud_unsupported`), calls nothing and
never falls back to a Commercial host. The label coverage for `unity_catalog` on Government is
"not connected" with reason `unity_catalog_not_supported_in_government`. `allowed_hosts` is
`azuredatabricks.net`, matched by DNS-label suffix, never by substring.

## Content fields present and dropped

Present in vendor responses: catalog, schema, table and column names, tag keys and values, lineage
names, paths, entity metadata, the creating principal. Dropped before anything leaves the
connector: everything except the fields in "Fields used". Tag data is plain text and may be
replicated globally by Databricks; NeuroSphere keeps tag keys and values only as label ids and
names, and never logs them, puts them in a status or writes them to an audit record (ids and
counts only). Table data is never read.

## Degradation if absent

| Condition | Result |
|---|---|
| No config, credential, grant or warehouse permission (HTTP 401 or 403, or a failed statement) | reason `unity_consent_missing` or `unity_statement_failed`; labels "not connected"; effective sensitivity is NeuroSphere's own value |
| Workspace or warehouse not found (404) | reason `unity_not_found` |
| Rate limited (429) | reason `rate_limited`, the runner backs off |
| Truncated statement, chunk cap or request cap | `labels_complete` false: stored labels stay, nothing is removed, coverage `partial` |
| Governed tag table unreadable (Beta) | only `class.*` classifications are kept and the run is incomplete |
| Lineage unreadable or off | edges are neither added nor ended |
| Government | config refused, labels "not supported in Government" |
| Empty result | never treated as complete, so nothing is removed |
| Push target | not registered: `lineage_push` intents stay advisory with "no supported write connector"; the labels page says "push-back not available for unity_catalog: <reason>" |

## Fixtures recorded

none recorded: synthetic statement responses only, inline in
`connectors/reference/unity-catalog/tests/unity_tests/unity_fakes.py`, written from the documented
shapes above. The push connector is tested against an in-memory fake of the transport port.
OPEN for PRP-136: a live read in an approved Commercial workspace with the read grants above
(`NS_LIVE_APPROVED=1`, operator approval), confirmation of the Statement Execution response schema,
the external lineage REST paths and fields, and a create, read-back and delete run with the
separate write identity. Only after that run may the push target be registered.
