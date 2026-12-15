### Added
- A generic `connector_runner` worker role (PRP-117, PR #535) that discovers installed connector packages, runs each stored configuration on its own interval with a per-configuration lease, and records state, coverage and freshness. It is off unless `NS_WORKER_ROLES` includes it.
- Ten estate connector packages (Entra identity, Purview, Unity Catalog, Microsoft 365 Copilot, GitHub Copilot, Cursor, ChatGPT Enterprise, Anthropic Claude, Entra shadow AI, GitHub Issues), all `not_built`: they call no vendor yet.
- An admin Coverage page and `GET /api/v1/admin/sources/coverage`, showing every installed connector. A connector whose worker stops reporting shows as stale, and unknown values are labelled, never shown as 0.
- Connector egress limited to https on each connector's declared hosts, pinned to vetted public addresses; managed-identity tokens only for declared scopes; vendor user ids pseudonymised with a per-configuration salt.
- Two Cosmos containers, `connector_status` and `estate_usage`, and PostgreSQL migration `0002_connector_estate`.
- A verification template and `scripts/connector_estate_check.py`, which fails a connector marked built without a complete verification file, and a generated `docs/connectors/estate-coverage.md`.

### Security
- Connectors cannot write governance decisions: approval, classification, ownership, grants and steward-curated relationships stay out of reach of every connector.
