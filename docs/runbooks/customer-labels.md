# Customer labels

PRP-120. NeuroSphere can read the labels a customer already applies to data in another catalog,
turn them into NeuroSphere sensitivity categories through a mapping a steward edits, and use the
result when it answers "who touches PII". The page is "Customer labels" in the admin console
(`/admin/labels`). NeuroSphere never writes a label back to the source catalog.

## Microsoft Purview is retiring

The one connector built so far reads Microsoft Purview. Microsoft announced on 2026-11-12 that
Purview data governance is retiring: no new accounts, end of support on 2027-11-12, successor
Microsoft Fabric OneLake catalog (issue 585). The connector is therefore thin, read-only and for
existing accounts only. Every screen that names Purview says "retiring" and shows 2027-11-12:
the Customer labels page and banner, this runbook, and the connector coverage page.

The label model, mapping, precedence rule, label routes and screens do not depend on Purview. A
Unity Catalog connector (PRP-121) and a later Fabric connector use the same pieces.

Sensitivity labels on Data Map assets are a preview feature and are not supported in Azure
Government. In Government the connector is not run (the config is refused with
`connector_cloud_unsupported`), and the page says labels are not supported in Government.
Details and sources: `docs/connectors/verification/purview.md`.

## Operator steps for a Purview account

1. In the Purview governance portal, give the connector's managed identity the built-in Data Reader
   role on the collections to read. NeuroSphere never grants roles and never edits collections.
2. In Connectors, add a connector of kind `purview` with the setting `account_name`, optionally
   `collections` (a short list) and `read_lineage`. The credential is the managed identity.
3. Wait for the first run. Coverage shows on the Customer labels page and on the connector coverage
   page.

A 401 or 403 from Purview shows as "consent missing". It does not remove anything already read.

## Mapping workflow (steward)

A label does nothing until a steward maps it. On the Customer labels page the "Labels no mapping
covers" table lists labels seen on assets of the selected domain. "Add to mapping" puts one in the
editor; pick one to ten sensitivity categories and optionally a classification, then "Review and
save". The save shows the exact change, needs the `catalog.curate` permission on the domain, sends
`If-Match`, and writes an audit record. If the mapping changed meanwhile, reload it and review
again. A label with no mapping never changes any value and is never guessed.

## Precedence

For each asset, categories and classification are decided separately:

1. The asset's own declared value (non-empty `sensitivity_categories`, or a `classification` other
   than `unknown`) wins whole. The entity page then shows the Purview label as "customer label,
   overridden by steward value".
2. Otherwise the union of the categories of the asset's mapped labels, across systems. The
   classification is the most restrictive mapped one (restricted, confidential, internal, public).
3. Otherwise what NeuroSphere infers (nothing is inferred today, so this tier is empty).
4. Otherwise "not assessed". Not assessed is never read as "none".

To let a label apply, a steward clears the declared value. Connectors never write the declared
fields, so clearing a label in the source clears it here on the next complete run.

## What connected, partial and not connected mean

- Not connected: no connector is configured or built, the credential or role is missing, or the
  cloud does not support labels. Answers use NeuroSphere's own values only.
- Partial: some assets matched, the last run was incomplete or failed, or labels are not supported
  for part of the estate. The banner shows assets matched out of assets in scope and the count of
  unmapped labels.
- Connected: the last run completed. This says the labels were read. It does not say the labels
  are right or that the data is compliant.

A failed, truncated or empty read never removes labels or ends lineage edges already recorded, and
never lowers a value below NeuroSphere's own.

## Where the state shows

The banner appears on the data access page, in the policy editor above a `data_sensitivity_access`
rule, on the entity page of a data asset and on the Customer labels page. Routes, all under
`/api/v1/catalog/labels/domains/{domain}`: `GET status`, `GET mappings`, `GET unmapped` (`data.read`)
and `PUT mappings/{mapping_id}` (`catalog.curate`). Label names are kept out of logs and audit
records; only ids and counts appear there.

## Open

The live read against a real Purview account is not run in CI. It is handed to PRP-136 and needs
`NS_LIVE_APPROVED=1` and an approved account. The field that carries a sensitivity label on a Data
Map asset was not found in the documentation, so only classifications and lineage are read until it
is confirmed.
