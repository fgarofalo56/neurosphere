# neurosphere-connector-purview

Thin, read-only connector for an EXISTING Microsoft Purview account (kind `purview`, mode `read`).
Microsoft Purview data governance (Data Map, Unified Catalog) is retiring: no new accounts can be
created and support ends 2027-11-12. The successor is the Fabric OneLake catalog (issue 585), which
will feed the same cloud-neutral label model.

It reads classifications, Data Map asset labels and (optionally) lineage through the Data Map data
plane search and lineage APIs, matches assets to NeuroSphere grounding sources by normalised
`qualifiedName` against `resource_ref`, and hands one `LabelRun` to the label projection. It never
writes to Purview, never creates a catalog entity and never produces a `sensitivity_label` (the
field was not found in the documentation). Azure Government is not enabled: sensitivity labels are
not supported there and the Government token audience was not found.

Settings: `account_name`, `collections` (comma-separated, at most 8), `read_lineage`.
Role: Data Reader only (granted by the operator). Details and OPEN items:
`docs/connectors/verification/purview.md`; operator steps: `docs/runbooks/customer-labels.md`.
