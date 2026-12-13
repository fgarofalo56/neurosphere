### Added
- PostgreSQL stores for AWS, GCP and Kubernetes (PRP-89, PR #525): catalog and its relationships, catalog review queue, access policy and policy administration, revocations, audit chain and admin configuration. They are used when `NS_PLATFORM` is not `azure`. Azure deployments are unchanged. `/readyz` stays at 503 on these platforms until PRP-90 and PRP-91 add the remaining stores.
- Schema command `python -m neurosphere_adapters_postgres.schema` with `--check`, `--apply` and `--generate`. The API never changes the schema; it checks it at startup and reports the readiness step `postgres`.
- `NS_POSTGRES_*` settings. Outside `NS_ENV=local`, passwords are refused and connections must be encrypted. Token sign-in arrives with PRP-94.
- Shared conformance checks for policy, revocation, audit, admin configuration, the catalog and the review queue. They run on the in-memory stores, on PostgreSQL 18.7 and, for the first four, on the Cosmos emulator. `scripts/portable/run_conformance.py` and the `portable-conformance` workflow run them.
- Runbook `docs/runbooks/postgres.md`.

### Changed
- The platform port inventory lists the PostgreSQL stores for AWS, GCP and Kubernetes.
- An adapter package can register a startup step through `neurosphere_core.platform.startup`, and the API waits for it before it reports ready.

### Security
- The audit table refuses UPDATE, DELETE and TRUNCATE in the database. Audit verification also reports records that were moved or planted outside the chain.
