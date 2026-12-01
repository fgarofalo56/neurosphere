# Catalog registration, history and completeness

PRP-76. How a steward registers an agent with an owner and declared data scopes, reads what changed
between versions, triages agents that telemetry found but nobody registered, and reads the metadata
completeness figure. Everything here describes what the catalog holds. A completeness percentage
says how many registered agents carry three metadata fields; it says nothing about the quality of
those values, about an agent's behaviour, or about any compliance or authorization status.

## What a steward does

1. **Register with an owner and data scopes.** In `/catalog`, choose **New entity**. An agent form
   takes display name, platform, source id, tags, capabilities and environment, an **Owner** picker
   (active `owner` entities) and a **Data scopes** picker (active `grounding_source` entities, each
   marked reads or writes). Review the diff and confirm with a reason. The entity is saved first.
   Then one edge is asserted per owner and per scope, and the result panel shows each edge as
   created, already existed, or failed with its reason code. A failed edge never hides the saved
   entity and never leaves a silent partial success. The semver check is on the **AgentVersion**
   form (field `semver`); the free-text `version_label` is not checked.
2. **Read history and compare versions.** Open the entity page and choose the **History** tab. It
   lists stored revisions newest first with the operation, time, changed field names and a
   **Gap** row for any version that has no stored revision. Choose two versions (the older first)
   to see field changes with the capabilities and tags added or removed called out. **Declared data
   scopes (current)** is listed beside the diff.
3. **Triage undeclared agents.** `/catalog/undeclared` lists draft agents that the telemetry
   projection created and that no steward has registered, with first and last seen. **Register**
   opens the edit form prefilled for that draft. Agents already registered (active) or deprecated
   are not listed, and candidates still in quarantine are not agents yet.
4. **Read the completeness tile.** The explorer shows, for registered (active) agents in the
   caller's readable domains, the share that has an owner, a version label, capability tags, and all
   three together. With no agents the ratio is shown as "not enough data", never 0 or 100.

## Routes and permissions

All routes are also served at the alias without the `/api/v1` prefix (see `api-path-aliases.md`).
Customer, cloud and domain always come from the caller's identity; a scope field in a body is
refused with 422, and a query string or header naming one is ignored.

| Purpose | Route | Permission | Audit operation |
|---|---|---|---|
| List revisions of one entity | `GET /api/v1/catalog/versions?entity_id=` | `data.read` | `catalog.versions` |
| Diff two revisions | `GET /api/v1/catalog/versions/diff?entity_id=&from=&to=` | `data.read` | `catalog.versions` |
| Assert an owner or data-scope edge | `POST /api/v1/catalog/edge-assertions` | `catalog.curate` on the source entity's domain | `catalog.edge_assert` |
| Undeclared agents | `GET /api/v1/catalog/undeclared-agents` | `data.read` | `catalog.undeclared` |
| Completeness | `GET /api/v1/catalog/completeness` | `data.read` | `catalog.completeness` |

Reads write one allowed-read audit record holding the domains read and the result count, never an
entity or revision id. An entity outside the caller's scope answers 404, the same as a missing one.
The edge-assert route writes a denial record for every refusal and stores nothing.

## Reason codes

| Where | Code | Meaning |
|---|---|---|
| Entity create or update | `invalid_version_label` (422) | The AgentVersion `semver` is not a semantic version |
| Entity update to `active` | `registration_blocked` (422) | The registration check is in enforce mode and the approval state is not `approved` |
| Edge assert | `relation_not_allowed`, `source_type_not_allowed`, `target_type_not_allowed`, `invalid_entity_id` (422) | Only `owned_by`, `reads` and `writes` with the listed entity types are accepted |
| Edge assert | `scope_mismatch` (403) | An id names another cloud or customer |
| Edge assert | `domain_not_curatable` (403) | The caller cannot curate the source entity's domain |
| Edge assert | `source_not_found`, `target_not_found` (404) | Missing or outside the caller's scope |
| Versions | `entity_not_found`, `revision_not_found` (404), `revision_range_invalid` (422) | Unreadable or missing entity or revision; `from` must be lower than `to` |
| Versions | `revisions_unconfigured` (503) | The revision store is not configured (see below) |
| Entity write response | header `X-NeuroSphere-Warning: revision_write_failed` | The entity was saved but its revision could not be stored |

Asserting an edge that already exists is idempotent: 200 with `created` false and the edge
unchanged. A new edge is 201 with provenance method `declared`, status `asserted` and an evidence id
of the form `declared:<correlation id>`.

## The `catalog_revisions` component

`catalog_revisions` is an optional runtime component and never blocks readiness. With Cosmos
configured it uses the `catalog_revisions` container on the shared client; under `NS_ENV=local`
without Cosmos it uses an in-memory store (sandbox and tests only); otherwise it is disabled with a
logged reason. When it is off:

- the two versions routes answer 503 `revisions_unconfigured` and the History tab says history is
  not switched on for this environment;
- entity creates and updates are unaffected and write no revision;
- when the store is configured but a single write fails, the entity write still succeeds, the
  response carries the `revision_write_failed` warning header, a counter records it, and History
  shows a visible gap for that version.

## Design decisions to know

- **Data scopes are edges, not entity fields (decision 9).** A scope is a `reads` or `writes` edge,
  so revisions and the diff carry only field, capability and tag changes. History lists the
  current declared scope edges beside the diff; it cannot show how scopes changed over time.
- **Semver lives on AgentVersion only (decision 10).** The Agent has no version field, so the
  completeness "version label" metric counts agents with at least one linked AgentVersion that has a
  non-null `semver`, and the response `basis` says so.
- **Reconstructed revisions (decision 11).** An entity written before revisions existed shows its
  current state as one revision flagged `reconstructed`. It is never stored and no earlier version
  is invented.

## Scan bounds

The undeclared and completeness reads are bounded scans (entity pages, 500 rows, edge pages). When a
bound stops a scan the response sets `truncated` and the page shows a partial-result note: a partial
list or percentage covers only what was reached.

## Not covered

No user delete or purge of revisions, no restore or rollback of an entity, no automatic
reconciliation job, no bulk edge assertion (use import), and no claim that an estate or an agent is
complete, high quality or meets any framework.
