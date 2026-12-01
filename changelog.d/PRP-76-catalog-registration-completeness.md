### Added
- Catalog version history (PRP-76): every catalog create, import, update, deprecate and
  recertify now records an immutable revision in a new optional `catalog_revisions` store.
  `GET /api/v1/catalog/versions` lists revisions newest first with gaps marked, and
  `GET /api/v1/catalog/versions/diff` compares two versions, calling out added and removed
  capabilities and tags. Entities written before this release show one `reconstructed`
  revision; no earlier version is invented.
- `POST /api/v1/catalog/edge-assertions` declares an owner (`owned_by`) or a data scope
  (`reads`, `writes`) as an audited edge with provenance `declared`. Only those relations
  are accepted, and a repeated assertion returns the same edge.
- `GET /api/v1/catalog/undeclared-agents` lists draft agents that telemetry discovered and
  nobody registered. `GET /api/v1/catalog/completeness` reports, for registered agents in
  the caller's scope, the share with an owner, a semantic version and capability tags.
  Ratios are `null` when there are no agents, and the numbers say nothing about quality or
  compliance.
- The registration form takes owner, tags, capabilities, environment, a semantic version
  (AgentVersion only, checked client-side and server-side) and data scopes, and reports
  each declared edge's result. Entity pages gain a History tab with a two-version diff.
  The new `/catalog/undeclared` page offers Register for each draft, and the catalog
  explorer shows a completeness tile. The find-an-agent page now shows the completeness
  percentage.
- Runbook `docs/runbooks/catalog-registration.md`.

### Changed
- A catalog save whose revision write fails still succeeds and returns
  `X-NeuroSphere-Warning: revision_write_failed`; the header is now exposed through CORS.
- Under an `enforce` registration policy, creating or importing an AgentVersion as `active`
  without approval is refused with `registration_blocked`. `audit` and `off` modes are
  unchanged.
- A semantic version that does not parse is refused with `invalid_version_label`.
