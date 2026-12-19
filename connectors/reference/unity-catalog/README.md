# neurosphere-connector-unity-catalog

Databricks Unity Catalog estate connector (kind `unity_catalog`, mode `read`, PRP-121). It reads
table and column tags, governed tag keys and, with `read_lineage`, table lineage of the configured
catalogs through fixed SELECT statements on a SQL warehouse (Statement Execution API) and feeds the
cloud-neutral label model with `system: unity_catalog`. Azure Commercial only.

`neurosphere_connector_unity_catalog.lineage_push.UnityLineagePushConnector` is the `lineage_push`
write connector. It ships without an HTTP transport (the external lineage REST paths are not yet
verified) and is not registered. See `docs/connectors/verification/unity-catalog.md` and
`docs/runbooks/lineage-push-back.md`.
