# Unity Catalog labels and lineage push-back

PRP-121. Two parts: a read-only Databricks Unity Catalog connector that feeds the Customer labels
page, and an optional `lineage_push` action that writes NeuroSphere's agent-to-data lineage into
the customer's catalog. The read connector is built. The push action is built and tested against
fakes, but no target is registered in any deployment yet, so every `lineage_push` intent is
advisory and nothing is written anywhere.

## What is built and what is not

| Part | Commercial | Government |
|---|---|---|
| Unity Catalog read (tags, classifications, table lineage) | built | not built (no Unity Catalog in Azure Government) |
| Unity Catalog lineage push | connector built, not registered: the Databricks REST paths for external lineage are unverified | not built |
| Microsoft Purview lineage push | not built: Purview data governance is retiring, end of support 2027-11-12 | not built |
| Microsoft Fabric lineage push | issue 585 | issue 585 |

Sources and the per-signal decisions are in `docs/connectors/verification/unity-catalog.md` and
the "Lineage write" section of `docs/connectors/verification/purview.md`.

## Read connector: operator steps

The read identity and the write identity are separate. The read identity never holds a write
privilege.

1. Give the connector's managed identity access to the Databricks workspace and to one SQL
   warehouse it may use to run statements.
2. Grant it, in Unity Catalog: `USE CATALOG` on `system`, `USE SCHEMA` and `SELECT` on
   `system.access` and `system.tags`, and `BROWSE` on each catalog to read. NeuroSphere never
   grants privileges.
3. In Connectors, add a connector of kind `unity_catalog` with `workspace_host` (the
   `adb-....azuredatabricks.net` host), `warehouse_id`, `catalogs` (up to 8, comma separated) and
   optionally `read_lineage`. The credential is the managed identity.
4. Map the labels on the Customer labels page. Unity tags named `class.*` arrive as
   classifications; other governed tags arrive as `key=value` tags; ungoverned tags are ignored.

Tables match grounding sources by their three-level name (`catalog.schema.table`, compared in
lower case). Unmatched tables are only counted. A partial, truncated or failed read never removes a
label or a lineage edge and never lowers a sensitivity value.

## Lineage push: how it works

On the Customer labels page, "Propose lineage push" previews what a push would write for the
selected domain: the agent `reads` and `writes` edges whose grounding source has a Unity table
name, and every object the push would create, by name. Only `asserted` and `curated` edges go by
default; "Include inferred edges" adds inferred ones. Hidden (rejected) edges never go. One push
carries at most 500 edges.

"Propose lineage push" drafts a `lineage_push` action intent. The diff is the export itself, and
the confirmation hash binds its digest, so a changed edge set is a new intent. The intent then
follows the one action executor path:

1. someone other than the requester approves it (pinned; a review policy cannot loosen it);
2. the executor rechecks the requester's permission and writes an audit record before applying;
3. it creates one external metadata object per agent (named `ns_<digest>_<agent>`, so it is
   recognisably NeuroSphere's) and one relationship per edge;
4. it reads the target back and compares exactly what this export planned; anything missing or
   unexpected fails verify;
5. on a failed verify or a failed write it removes what it created and audits the outcome.

Rollback and verify only look at objects named for this export. NeuroSphere never edits or deletes
lineage it did not create.

The generic intent route, chat and MCP cannot draft a `lineage_push`: only the lineage export route
builds the export from the caller's own scope.

## Enabling push-back (not possible yet)

`NS_LINEAGE_PUSH_ENABLED` defaults to `false`. Setting it to `true` with
`NS_LINEAGE_PUSH_UNITY_WORKSPACE_HOST` still registers nothing today: the worker logs
`write target not registered: lineage_push (unity_lineage_rest_unverified)` and the page says
"Push-back not available for Databricks Unity Catalog: the Unity Catalog lineage API is not
verified yet." A push target is registered only after its create, read-back and delete calls are
verified against documentation and a live run (PRP-136).

When it is enabled, the write identity needs, separately from the read identity:
`CREATE EXTERNAL METADATA` on the metastore, `MODIFY` on the external metadata objects it creates,
`SELECT` on tables that agents read and `MODIFY` on tables that agents write. `MODIFY` on customer
tables is a broad grant; review it with the data owner before granting.

## What the page says

- "Push-back not available for Microsoft Purview: retiring (end of support 2027-11-12)."
- "Push-back not available for Databricks Unity Catalog: lineage push is switched off in this
  deployment." when `NS_LINEAGE_PUSH_ENABLED` is false.
- "Unity Catalog is not available in Azure Government" in a Government deployment.

## Open

The live Unity Catalog read and any live push, read-back and rollback are open for PRP-136. They
need an approved Commercial workspace and the operator's grants.
