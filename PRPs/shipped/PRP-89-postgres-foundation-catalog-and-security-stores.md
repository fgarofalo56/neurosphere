---
name: PRP-89-postgres-foundation-catalog-and-security-stores
status: shipped
shipped: 2026-12-12
pr: 525
ac_not_met: [AC2, AC5]
started: 2026-12-12
priority: P1
order: 80
review: required
created: 2026-11-16
model: opus
orchestrator_model: opus
implementer_model: sonnet
execution: session
max_lanes: 4
phase: 8
ns: NS-02, NS-07, NS-08
depends_on: [PRP-85-deployment-target-ports-and-adapter-boundary, PRP-87-api-composition-seam-and-adapter-packages, PRP-102-encrypted-interaction-store-and-retention]
wave: W36
branch: prp-89-postgres-foundation
allow_parallel: true
issues: [523, 528, 529, 530, 531]
---

# PRP-89: PostgreSQL foundation, catalog and the security-critical stores

## Goal
Ship the PostgreSQL document-store foundation in the `neurosphere_adapters_postgres` workspace package and run the catalog (documents and graph adjacency), the catalog review queue, policy and policy administration, revocation, the audit hash chain, audit search and admin config on it, each proven by a shared conformance suite that runs on the in-memory twin, the Cosmos emulator where one exists, and a local PostgreSQL container. It is for the operator who installs NeuroSphere on AWS, GCP or an on-prem cluster (owner decision 2026-11-16), where Cosmos DB does not exist, and for PRP-90, PRP-91 and PRP-94, which build on the pool, the collection helper, the schema generator and the conformance harness this PRP provides. Security weight: these are the stores that hold who may do what (policy), who is blocked (revocation) and what happened (audit); every guarantee the Cosmos implementations give that authorization depends on must hold on PostgreSQL, proven by a test, not asserted.

Out of scope: data-plane stores (ledger, aggregates, outbox, ingestion markers, quarantine, price snapshots: PRP-90); control-plane stores and PostgreSQL full-text search (PRP-91); IAM database authentication and the token provider bodies (PRP-94 fills the hook this PRP defines); Helm values and the in-cluster PostgreSQL operator (PRP-96); backup and restore tooling (PRP-98); migration of an existing Cosmos deployment (OPEN, design section 9 item 6); the composition seam and the dependency pins (PRP-87).

## Why
- Original PRD 5f (`git show 9fbf5f4c:docs/PRD.md`, lines 96-106): "Platform deployable via containerized/IaC templates to Azure, AWS, GCP, or on-prem Kubernetes, with provider-specific managed-service substitutions (e.g., Event Hubs vs. MSK vs. Pub/Sub) behind a common abstraction layer." and the criterion "Core platform logic (ingestion normalization, graph API, recommendation engine, copilot) is cloud-agnostic; only infra adapters differ." The story "As an enterprise customer with data-residency requirements, I want an on-prem/air-gapped deployment option" needs a store that runs in-cluster.
- v1.2 excluded it: `docs/PRD.md:4` ("third-party AI providers are connector targets, not a commitment to deploy the platform on AWS/GCP/on-prem"), `docs/PRD.md:57` ("AWS/GCP hosting, classified/air-gapped deployment ... are outside the initial baseline"), `PRP.md:7` ("No commitment to platform hosting on AWS/GCP/on-prem"). On 2026-11-16 the owner decided to add back all four targets (Azure, AWS, GCP, on-prem Kubernetes); PRP-85 amends those lines.
- Every store is Cosmos by construction: the policy admin repository holds the only transactional batch in the codebase (`packages/core/neurosphere_core/auth/scope/policy_admin.py:553`, `execute_item_batch` with `partition_key=policy.customer_id`), and the audit chain depends on a create-only record insert plus an ETag-guarded tail (`packages/core/neurosphere_core/audit/store.py:48-71`, `audit/cosmos_store.py:120-131`).
- The catalog already has the best seam in the repo: `DocBackend` with three methods (`packages/core/neurosphere_core/catalog/repo/backend.py:90-103`) and a structured, allowlisted `Query` (`:54-80`); a PostgreSQL backend under `CatalogEngine` (`catalog/repo/engine.py:112`) runs the whole catalog and graph without a graph database.
- Only four store Protocols have a shared conformance module (`packages/core/tests/catalog/repo_conformance.py`, `packages/core/tests/{pricing,evaluation,recommendations}_cosmos/conformance.py`; plus `packages/core/tests/review_queue_cosmos/contract.py`). Policy, revocation, audit and admin config have only per-implementation tests (`packages/core/tests/admin/test_policy_admin*.py`, `packages/core/tests/auth/revocation/`, `packages/core/tests/audit/`), so "conformance-tested" would be false without new suites (design section 4.1).
- `CONTAINERS` (`packages/core/neurosphere_core/stores/containers.py:98-199`, 30 containers with partition key paths and TTL) is the single schema source to generate PostgreSQL tables from, so no second schema is maintained by hand.

## Acceptance criteria
- [x] Given `docker compose -f infra/compose/portable/postgres.yml up -d --wait`, When `python scripts/portable/run_conformance.py --backend postgres` runs, Then every suite under `tests/conformance/catalog_backend` and `tests/conformance/documents_security` passes on PostgreSQL, the same checks pass on the in-memory implementations under plain `pytest`, and each suite's deliberately broken implementation fails at least one check. Evidence: `scripts/portable/run_conformance.py --backend postgres` 265 passed; in-memory suites and broken implementations in `tests/conformance/{catalog_backend,documents_security}`.
- [ ] Optimistic concurrency: for catalog, review queue, policy, admin config and the audit tail, a replace with a stale ETag fails with the same neutral error the Cosmos implementation raises (`StaleVersionError` / `DocPreconditionFailedError` / `TailConflictError`), a replace of a missing document is distinguishable from a stale one, and every successful write returns a new ETag.
- [x] Policy transaction: `put_principal_policy` writes the principal document and the policy head in one database transaction; Given a concurrent head change, Then the write retries exactly as `CosmosPolicyAdminRepository` does and ends in `policy_head_contended` after the same retry budget; Given a stale principal ETag, Then nothing is written (neither row changes) and the error is `policy_modified`. A fault injected between the two statements leaves both rows unchanged. Evidence: `tests/conformance/documents_security/test_policy_conformance_postgres.py` (fault injection, first-ever write, concurrent writers).
- [x] Audit chain: `create_record` on an existing `(chain_id, sequence)` raises `SequenceTakenError`; concurrent appenders produce a gap-free, strictly increasing sequence; `query_range` returns records sorted by sequence; records read back verify through the existing chain verification, and a record altered directly in the table fails verification. UPDATE and DELETE on the audit record table are refused by the database, not only by the code. Evidence: `tests/conformance/documents_security/test_audit_conformance_postgres.py` (20 writers, tampering, refused UPDATE, DELETE and TRUNCATE).
- [ ] Revocation: a stored entry is returned until its retention expires, an `until_lifted` entry (no TTL) never expires, an expired entry reads as absent before the sweeper runs, and a store error reaches `CachedRevocationChecker` as a transient error so the existing fail-closed behaviour holds (`packages/core/tests/auth/revocation/test_fail_closed.py` passes against the PostgreSQL store).
- [x] Isolation: every statement the collection helper builds binds the partition columns of its container; a query or point read for customer A (or domain D1) never returns a document of customer B (or domain D2) in any conformance check, including keyset paging and catalog graph traversal; a call without a partition value is refused before any SQL runs. Evidence: `test_pg_collection.py`, `test_collection_postgres.py`, `test_catalog_isolation_postgres.py`; the one exception is clarification 15.
- [x] No generated SQL: every statement is a fixed, parameterised template; field names come only from the existing allowlists (`catalog/repo/backend.py` `FIELDS`); a test feeds hostile field names and values and asserts refusal or parameter binding. Evidence: statement enumeration and hostile names in `test_pg_collection.py` and `test_catalog_backend_statements.py`.
- [x] Governance-core containers: the schema generator and migrations cover every container in `CONTAINERS` at execution, including the governance-core ones declared by earlier waves (`interaction_index`, `interaction_capture_policies` (PRP-102), `policy_definitions`, `policy_violations`, `policy_exceptions` (PRP-102), `notification_outbox` (PRP-102), `connector_status`, `estate_usage` (PRP-117), `ai_systems`, `risk_determinations`, `impact_assessments`, `alert_rules`, `incidents`, `attestations`, `attestation_campaigns` (PRP-127), `safety_evaluation_records` (PRP-131); `catalog_revisions` and `recommendation_feedback` likewise if declared), with the declared partition columns; a parity test fails when a declared container has no table, so `--check` has no drift. The store implementations for them are PRP-90 and PRP-91. Evidence: parity test in `test_pg_schema.py`: every entry of `CONTAINERS` has a table; `--check` reports no drift.
- [x] Schema: `python -m neurosphere_adapters_postgres.schema --check` reports no drift between `CONTAINERS` and the versioned migrations; applying the migrations twice is a no-op; an unknown applied migration refuses startup with a reason code. Evidence: `test_pg_schema.py` and `test_collection_postgres.py` (repeat apply, unknown, missing and changed migration).
- [x] Selecting PostgreSQL through the PRP-87 backend selector (`NS_PLATFORM` other than `azure`, resolved by `select_backends`) composes the API with every store of this PRP on PostgreSQL: the components `authz`, `policy_store`, `revocation`, `catalog`, `audit`, `policy_admin` and `revocation_service` are `ok`, the `postgres` startup step is `ok`, an authenticated catalog read and an audited policy write succeed (clarification 11: `/readyz` as a whole stays 503 until PRP-90 and PRP-91 supply the other required stores); with the selector unset, behaviour and goldens on Azure are unchanged (existing suites and `services/api/tests/test_openapi_drift.py` pass). Evidence: `test_composed_api_postgres.py`; `composition_snapshot` goldens and `test_openapi_drift.py` unchanged.
- [x] No password or DSN with credentials appears in logs, exceptions, readiness reasons or settings `repr`; outside `NS_ENV=local` a password setting is refused (credential comes from the token-provider hook, PRP-94). Evidence: `test_pg_settings.py`, `test_pg_errors.py`, `test_pg_registration.py`.
- PRP exit: touched suites and the portable conformance run pass locally with output recorded, ruff, pyright, `validate_planning.py` pass; PR open with CI green.

## Clarifications (decided)
| # | Question | Options offered | Decision |
|---|----------|-----------------|----------|
| D-1 | Hosting axis (program decision D-1) | new `DeploymentTarget` axis beside `NS_CLOUD`; widen the cloud enum | Decided by the owner 2026-11-16: a new `DeploymentTarget` axis (`NS_PLATFORM` = azure, aws, gcp, kubernetes; default azure) beside the existing `NS_CLOUD` boundary class; `government` is valid only with azure; canonical IDs are unchanged (they keep the `commercial:` first segment on AWS, GCP and on-prem). Recorded in the PRP-85 multicloud-hosting ADR |
| D-2 | Backend strategy (program decision D-2) | a native service adapter per cloud; one portable backend set | Decided by the owner 2026-11-16: one portable backend set (PostgreSQL, Kafka API, S3 API plus native GCS, generic OIDC, OTLP, OpenAI-compatible/Bedrock/Vertex model adapters) running on each cloud's managed service or in-cluster, not a native service adapter per cloud (no DynamoDB, Firestore or Pub/Sub adapters). Recorded in the PRP-85 multicloud-hosting ADR |
| 3 | Driver | `asyncpg`; `psycopg` 3 | `asyncpg` (design says Apache-2.0). `psycopg` 3 is LGPL-3.0 and fails the licence gate (`scripts/licenses_report.py`). Item 1 verifies the pinned version and licence row in `uv.lock`, `docs/licenses.md` and ADR-0002 from the files, nothing from memory |
| 4 | Table shape | one table per container; one shared table | One table per `ContainerSpec`: `id`, partition columns from `partition_key_paths`, `doc jsonb`, `etag text`, `expires_at timestamptz null`; primary key (partition columns, `id`) |
| 5 | Audit document column (owner decision D-7 in PRP-85) | `jsonb`; `json` | Decided by the owner 2026-11-16 (D-7 default accepted): audit records stored as `json` (text-preserving) plus extracted `chain_id`, `sequence` columns, because `jsonb` reorders keys and refuses `\u0000`; the chain must re-verify from stored bytes |
| 6 | Tenant isolation mechanism (owner decision D-7 in PRP-85) | application predicates; row-level security | Decided by the owner 2026-11-16 (D-7 default accepted): mandatory partition arguments in `PgCollection` plus a test that every built statement binds them; RLS is a follow-up defence in depth (it complicates pooled sessions) |
| 7 | Audit search on PostgreSQL | new SQL search store; existing `RepositoryAuditSearchStore` | ASSUMPTION: compose the existing `RepositoryAuditSearchStore` (`services/api/neurosphere_api/audit/search_store.py:118`) over the PostgreSQL audit store; the Protocol lives in `services/api`, which adapter packages must not import. A SQL search store is a follow-up |
| 8 | TTL | native; read filter plus sweeper | Read-time filter `expires_at IS NULL OR expires_at > now()` plus a bounded sweeper tick (design 3.2) |
| 9 | Schema migration | ORM tool; plain versioned SQL | Versioned SQL migrations generated from `CONTAINERS`, a ledger table `ns_schema_migrations`, applied by an explicit CLI step, never implicitly at request time |
| 10 | Real managed database | run now; OPEN | OPEN: RDS, Aurora, Cloud SQL and AlloyDB runs need `NS_LIVE_APPROVED=1`; handed to PRP-98 / PRP-64 |
| 11 | `/readyz` ready on PostgreSQL (item 6) | keep; replace | Owner 2026-12-12: replaced. `REQUIRED_COMPONENTS` includes ledger, aggregates, evaluation, recommendations, HITL, reports and others that only PRP-90 and PRP-91 provide. The proof is component level (criterion 9) |
| 12 | `register_worker`, backend kinds | as written; the PRP-88 shape | PRP-88 dropped both. Worker ports are registered by the same `registration.register(registry)`, under the string values of `WorkerPortName` (`worker_documents`, `worker_catalog_store`, `worker_audit_chain`, `worker_admin_config`, `worker_policy_stack_stores`) and the core names. The adapter imports neither `services/api` nor `services/workers` |
| 13 | Audit search port and the startup step | builder edit; composition seam edit | Owner 2026-12-12: edit the seam, no builder. New neutral `neurosphere_core/platform/startup.py` (key `platform_startup`, Protocol with a step name and `prepare()`); `runtime/compose.py` runs it as a startup step named by the adapter (`postgres`), declared only when a non-Azure target registers one, so no Azure golden and no line of `runtime/status.py` changes; `runtime/backends/` supplies `RepositoryAuditSearchStore` over the registered `audit_store` when a target registers no search store of its own |
| 14 | Existing tests that pin the empty stub | keep; update | Owner 2026-12-12: `packages/adapters-postgres/tests/test_adapters_postgres_skeleton.py` and `services/workers/tests/worker_backends/test_backend_registry.py` are updated by item 6 |
| 15 | Catalog reads with `ScopeFilter.domains=None` (engine-internal alias uniqueness) | refuse; scope predicate | The only read without a partition value. `PgCollection` has a separate, explicitly named cross-partition query that refuses to build unless `cloud` and `customer_id` are bound. Every other call without its partition columns is refused before SQL |
| 16 | PostgreSQL major | 18; 19 | Owner 2026-12-12: 18 is the minimum; tested on `postgres:18.7-alpine`. One-row ADR-0002 edit in item 7 |
| 17 | Transport security | operator choice; enforced floor | `NS_POSTGRES_SSLMODE` defaults to `verify-full` outside local and refuses anything weaker than `require` there. With passwords refused outside local, a non-local install is unusable until PRP-94 supplies the token provider (`PortName.token_provider`) |
| 18 | Cosmos twin runs | skip; run | Owner 2026-12-12: only the Cosmos emulator service may be started, by the orchestrator, and it is stopped afterwards |
| 19 | Shared fixture location | item 2; item 1 | `tests/conformance/conftest.py` moves to item 1 so items 2 to 5 run in parallel. No `tests/conformance/__init__.py`: the existing `eventstream` and `objectstore` suites use unique basenames and load `checks.py` by path |
| 20 | `worker_documents` port | register; hold back | Owner 2026-12-12: held back. The worker guard in `runtime/factories.py` reads a registered `worker_documents` as "this platform can run the role", so registering it here made five roles stop refusing off Azure, and two of them would build a Cosmos client. PRP-90 registers it with the stores the roles need. The other four worker ports of clarification 12 are registered |

## Context manifest

### Files to read first
- `temp/audit/multicloud-program-design.md` sections 1.1, 3.2, 4, 7 and M5 - the scope source.
- `PRPs/backlog/PRP-85-*.md` and `PRP-87-*.md` - "Interfaces provided" (port names, selector, package skeleton, pins).
- `packages/core/neurosphere_core/catalog/repo/backend.py` - `DocBackend`, `Query`, `ScopeFilter`, `FIELDS`, `DocConflictError`, `DocPreconditionFailedError`.
- `packages/core/neurosphere_core/catalog/repo/cosmos.py:147-200` - `CosmosBackend`, how the engine is built over it.
- `packages/core/neurosphere_core/auth/scope/policy_admin.py:300-336,440-580` - Protocol, error mapping, the batch and retry loop (after PRP-87 the Cosmos half lives in its own module).
- `packages/core/neurosphere_core/auth/revocation/store.py`, `cosmos_store.py` - `RevocationStore`, per-item TTL, `until_lifted` without TTL.
- `packages/core/neurosphere_core/audit/store.py`, `cosmos_store.py`, `repository.py:72-120` - port, errors, append algorithm.
- `packages/core/neurosphere_core/admin/store.py:142-345` - `AdminConfigRepository`, `AdminConfigStoreBase` abstract hooks.
- `packages/core/neurosphere_core/stores/containers.py` - `ContainerSpec`, `CONTAINERS`, `TTL_PER_ITEM`.
- `packages/core/neurosphere_core/migrations/protocols.py` - `DocumentStore`, `LedgerStore` for the document-migration runner.
- `packages/core/tests/catalog/repo_conformance.py` and `tests/integration/catalog/test_repo_cosmos.py:37-48` - the CHECKS pattern and loading by file path.

### Interfaces consumed
- PRP-85 (`neurosphere_core.platform`): `DeploymentTarget` and `Settings.platform` (`NS_PLATFORM`); `errors.AlreadyExistsError`, `PortUnavailableError`, `ErrorTranslator`; `ports.TokenProvider` (`get_token(*scopes) -> AccessToken(token: SecretStr, expires_on)`); `registry.PortName`, `BackendContext`, `BackendRegistry.register(target, port, factory)` and entry-point group `neurosphere.backends` (PRP-87 declares one entry point per adapter package); `inventory.PortSpec`/`PORTS`; `tests/architecture/boundary.py` (`ADAPTER_PATHS` includes `packages/adapters-*/**`, `asyncpg` is a `FORBIDDEN_ROOTS` entry outside them).
- PRP-87: the API composition seam (`select_backends`, `BuildContext.backends`, `ctx.port`), the Azure provider `neurosphere_core.platform.azure.register` as the reference, the split of `policy_admin.py` into Protocol and Cosmos modules (if PRP-87 cut its item 6, import `PolicyAdminRepository` from the mixed `policy_admin.py`), the entry-point stub `neurosphere_adapters_postgres.registration:register`, the neutral error-translator registry in `core/clients/errors.py`, the `packages/adapters-postgres` skeleton with `asyncpg` pinned in `uv.lock`, `docs/licenses.md` and ADR-0002, the `portable` pytest marker and its exclusion from the default `addopts`, the PostgreSQL container image pin in ADR-0002.
- Shipped: every Protocol listed under "Files to read first"; `CatalogEngine`; `RepositoryAuditSearchStore`; `CachedRevocationChecker`; error taxonomy `StaleVersionError`, `NotFoundError`, `DependencyTransientError`, `InvalidSchemaError`.

### Interfaces provided
- Package `neurosphere_adapters_postgres`: `PostgresSettings` (env prefix `NS_POSTGRES_`: `HOST`, `PORT`, `DATABASE`, `USER`, `SSLMODE`, `AUTH` = `password|token`, `PASSWORD` local only, `POOL_MAX`, `STATEMENT_TIMEOUT_MS`); `create_pool(settings, *, token_provider=None)` (the token provider supplies the password per new connection; PRP-94 fills it); `PgCollection` (point read, insert, replace-if-match, upsert, delete, bounded parameterised query, `transaction()` scoped to one partition); `schema` module (`table_for(ContainerSpec)`, migration list, `python -m neurosphere_adapters_postgres.schema [--check|--apply]`); `TtlSweeper`; `translate_pg_error`.
- Stores: `PostgresDocBackend` (catalog `DocBackend`), `PostgresReviewQueue`, `PostgresPolicyRepository`, `PostgresPolicyAdminRepository`, `PostgresRevocationStore`, `PostgresAuditStore`, `PostgresAdminConfigRepository`, plus `PostgresDocumentStore` / `PostgresLedgerStore` for the document-migration runner.
- Registration modules: `neurosphere_adapters_postgres/registration.py` (PRP-87's entry-point stub, filled here) exposes `register(registry)` (entry point `neurosphere.backends`, PRP-85 `BackendRegistry`) and `register_worker(registry)` (PRP-88 lazy table, `WorkerBackendRegistry`), each calling the same-named functions in `registry/foundation.py` (this PRP), `registry/dataplane.py` (empty stubs, owned by PRP-90) and `registry/controlplane.py` (empty stubs, owned by PRP-91).
- Conformance harness: `tests/conformance/<port>/checks.py` exporting `CHECKS` plus a `broken.py`, `tests/conformance/conftest.py` fixtures (`pg_dsn` from the compose fragment, unique schema per session); `scripts/portable/run_conformance.py` discovering `infra/compose/portable/*.yml` and `tests/conformance/*/`; workflow `.github/workflows/portable-conformance.yml`. Later PRPs add directories and fragments, never edit the script or the workflow.
- Compose fragment `infra/compose/portable/postgres.yml` (own project name `ns-portable-postgres`, host port 55432, bound to 127.0.0.1).

### Patterns to match
- CHECKS table taking a fresh implementation, loaded by file path: `packages/core/tests/catalog/repo_conformance.py:628`, `tests/integration/catalog/test_repo_cosmos.py:37-48`.
- Contract kit plus a deliberately broken implementation: `tests/unit/connector_conformance/test_reference_connectors_conformance.py`.
- ETag create and replace with error mapping: `packages/core/neurosphere_core/mcp/cosmos_store.py:86-140`.
- Audit tail CAS: `packages/core/neurosphere_core/audit/cosmos_store.py:120-136`.
- Container registry export and drift CLI: `packages/core/neurosphere_core/stores/__main__.py`.

### Gotchas
- `jsonb` drops duplicate keys, reorders keys and rejects `\u0000` in strings; Cosmos accepts the latter. Conformance must include a document with a NUL-free but non-ASCII string and a key-order-sensitive audit record.
- `asyncpg` returns `jsonb` as text unless a codec is set; set the JSON codecs on every pooled connection in `init`, not per query.
- A replace that matches zero rows is either stale or missing: decide with the same statement (`RETURNING` plus a follow-up existence probe inside the transaction), never by a second unguarded read.
- `READ COMMITTED` is enough for a conditional `UPDATE ... WHERE etag = $n`; the policy transaction must still lock the head row (`SELECT ... FOR UPDATE`) or check it with the same conditional update, to match the Cosmos batch semantics.
- Revocations are partitioned by `principal_id` (`containers.py:101-107`), not customer; the principal id carries the customer segment. Keep the Cosmos partitioning, do not add a customer column the Protocol does not supply.
- The compose project name of the main stack is shared across worktrees; the portable fragment uses its own name and port. Within W36 this PRP holds the portable compose lane first, then PRP-92, then PRP-93. Use `127.0.0.1`.
- Registering an implementation in PRP-85's port inventory is an additive Tier-2 line (PRP-85 declares `PORTS` Tier-2 after it merges).
Shared rules and traps: `PRPs/reference/parallel-build-reference.md`.

## Ownership
```ownership
owns:
  - packages/adapters-postgres/neurosphere_adapters_postgres/__init__.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/registration.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/settings.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/pool.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/collection.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/errors.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/schema/**
  - packages/adapters-postgres/neurosphere_adapters_postgres/ttl.py
  - packages/adapters-postgres/neurosphere_adapters_postgres/foundation/**
  - packages/adapters-postgres/neurosphere_adapters_postgres/registry/**
  - packages/adapters-postgres/tests/**
  - tests/conformance/conftest.py
  - tests/conformance/catalog_backend/**
  - tests/conformance/documents_security/**
  - infra/compose/portable/postgres.yml
  - scripts/portable/**
  - docs/runbooks/postgres.md
  - packages/core/neurosphere_core/platform/startup.py
  - packages/core/tests/platform_startup/**
  - services/api/neurosphere_api/runtime/backends/neutral.py
  - services/api/tests/runtime_backends/test_platform_startup.py
  - services/api/tests/runtime_backends/test_neutral_defaults.py
tier1:
  - .github/workflows/portable-conformance.yml
  - services/api/neurosphere_api/runtime/compose.py
  - services/api/neurosphere_api/runtime/backends/__init__.py
  - services/workers/tests/worker_backends/test_backend_registry.py
  - docs/adr/0002-stack-pins.md
tier2_appends:
  - packages/core/neurosphere_core/platform/inventory.py
  - mkdocs.yml
must_not_touch:
  - packages/adapters-postgres/pyproject.toml
  - packages/adapters-postgres/neurosphere_adapters_postgres/dataplane/**
  - packages/adapters-postgres/neurosphere_adapters_postgres/controlplane/**
  - packages/adapters-postgres/neurosphere_adapters_postgres/search/**
  - packages/core/neurosphere_core/stores/containers.py
  - packages/contracts/**
  - services/api/neurosphere_api/runtime/builders/**
  - pyproject.toml
  - uv.lock
  - infra/helm/**
  - docker-compose.yml
```
`registry/dataplane.py` and `registry/controlplane.py` are created here as empty stubs and handed over: after this PRP merges, PRP-90 owns the first and PRP-91 the second.

## Implementation blueprint

Parallelization: item 1 first. Items 2, 3, 4 and 5 [P] after item 1 (disjoint files). Item 6 after 2-5. Item 7 last. Implementer models (owner 2026-12-12): opus for 1, 3, 4 and 6; sonnet for 2 and 5. Clarifications 11 to 19 override the item text below where they differ.

### Item 1 - Foundation: settings, pool, collection helper, schema, migrations, compose fragment
- Deliverable: first step, record in the PR description the `asyncpg` version and licence as found in `uv.lock`, `docs/licenses.md` and ADR-0002 (if absent, stop and add a `[serial-after: PRP-87]` dependency item; do not edit `uv.lock` here). Then `PostgresSettings`, `create_pool` with the token-provider hook and JSON codecs, `PgCollection` (partition arguments mandatory, fixed parameterised templates, keyset paging, single-partition `transaction()`), `translate_pg_error` into the PRP-85 neutral errors, the `schema` package (tables generated from `CONTAINERS`, versioned migrations, `ns_schema_migrations` ledger, `--check`/`--apply` CLI, audit table with `json` column and an UPDATE/DELETE-refusing trigger), `TtlSweeper`, `PostgresDocumentStore`/`PostgresLedgerStore`, the compose fragment, the shared `tests/conformance/conftest.py` fixture (clarification 19).
- Owned files: `tests/conformance/conftest.py`, `settings.py`, `pool.py`, `collection.py`, `errors.py`, `schema/**`, `ttl.py`, `infra/compose/portable/postgres.yml`, `packages/adapters-postgres/tests/test_collection.py`, `test_schema.py`, `test_settings.py`.
- Must NOT touch: `containers.py`, `pyproject.toml` files, `uv.lock`.
- Depends on: PRP-85, PRP-87 merged.
- Acceptance criteria: criteria 6, 7, 8 and 10 at helper level; password refused outside local; DSN never in `repr`; a statement builder test enumerates every template and asserts partition placeholders.
- Tests: `packages/adapters-postgres/tests/` (unit, no database) plus `tests/conformance/documents_security/test_collection_postgres.py` (marker `portable`).
- Pattern references: `stores/__main__.py`, `mcp/cosmos_store.py:86-140`.

### Item 2 - Conformance harness and the catalog backend  [P]
- Deliverable: `scripts/portable/run_conformance.py` (discovers fragments and suites, brings one fragment up, runs `pytest -m portable` on the matching directories, tears down), `tests/conformance/catalog_backend/` reusing `repo_conformance.CHECKS` by file path against `CatalogEngine` over `PostgresDocBackend` for both `PartitionKeyShape` values, plus a broken backend that ignores `if_match`; `PostgresDocBackend` in `foundation/catalog.py`.
- Owned files: `foundation/catalog.py`, `tests/conformance/catalog_backend/**`, `scripts/portable/**`.
- Must NOT touch: `packages/core/tests/catalog/repo_conformance.py` (load it, do not fork it).
- Depends on: item 1.
- Acceptance criteria: all catalog CHECKS pass on PostgreSQL and in-memory; the broken backend fails `check_stale_etag`; graph budgets suite (`packages/core/tests/catalog/test_graph_scope.py` checks reused where they take a repository) shows no cross-domain edge.
- Tests: `tests/conformance/catalog_backend/test_inmemory.py`, `test_postgres.py`, `test_broken.py`.
- Pattern references: `tests/integration/catalog/test_repo_cosmos.py:37-48`.

### Item 3 - Policy, policy administration and revocation  [P]
- Deliverable: `foundation/policy.py` (`PostgresPolicyRepository`, `PostgresPolicyAdminRepository` with the one-transaction write and the same retry and error reasons), `foundation/revocation.py` (`PostgresRevocationStore`, `expires_at` from retention, none for `until_lifted`); new shared suites `tests/conformance/documents_security/policy_checks.py` and `revocation_checks.py` run on in-memory, Cosmos (`integration` marker) and PostgreSQL, each with a broken implementation (non-atomic write; ignores expiry).
- Owned files: `foundation/policy.py`, `foundation/revocation.py`, `tests/conformance/documents_security/{policy,revocation}_*.py`.
- Must NOT touch: core policy and revocation modules.
- Depends on: item 1.
- Acceptance criteria: criteria 3 and 5; a fault-injection test aborts between the two statements and asserts both rows unchanged; customer A cannot read customer B's head or principal.
- Tests: the files above; re-run `packages/core/tests/admin/test_policy_admin.py`, `packages/core/tests/auth/revocation` with the PostgreSQL store through their existing fixtures where they accept a store.
- Pattern references: `policy_admin.py:530-580`, `auth/revocation/cosmos_store.py:88-160`.

### Item 4 - Audit chain and admin config  [P]
- Deliverable: `foundation/audit.py` (`PostgresAuditStore`: unique `(chain_id, sequence)`, tail row with ETag CAS, range query ordered by sequence), `foundation/admin_config.py` (`PostgresAdminConfigRepository` implementing the `AdminConfigStoreBase` hooks); shared suites `audit_checks.py` (concurrent append with 20 writers, tamper detection through the existing chain verification, refused UPDATE/DELETE) and `admin_config_checks.py`, each with a broken implementation.
- Owned files: `foundation/audit.py`, `foundation/admin_config.py`, `tests/conformance/documents_security/{audit,admin_config}_*.py`.
- Must NOT touch: `packages/core/neurosphere_core/audit/**`, `admin/**`.
- Depends on: item 1.
- Acceptance criteria: criteria 2 and 4; audit search through `RepositoryAuditSearchStore` over the PostgreSQL store returns the same pages as over the in-memory store.
- Tests: the files above.
- Pattern references: `audit/store.py:74-165` (in-memory twin with `simulate_overwrite`), `admin/store.py:348-400`.

### Item 5 - Review queue
- Deliverable: `foundation/review_queue.py` (`PostgresReviewQueue`), run through the existing shared contract `packages/core/tests/review_queue_cosmos/contract.py` loaded by file path.
- Owned files: `foundation/review_queue.py`, `tests/conformance/documents_security/review_queue_*.py`.
- Depends on: item 1.
- Acceptance criteria: the existing contract passes on PostgreSQL; enqueue is idempotent per item id; scope isolation by customer and domain.
- Tests: `tests/conformance/documents_security/test_review_queue_postgres.py`.
- Pattern references: `catalog/review_queue_cosmos.py:131`.

### Item 6 - Registration and composition
- Deliverable: `registration.py` (PRP-87's entry-point stub) exposes `register` and `register_worker`, each calling the same-named functions of `registry/foundation.py`, `registry/dataplane.py` and `registry/controlplane.py`; `registry/foundation.py` registers every store of this PRP through `BackendRegistry.register(target, PortName..., factory)` for `aws`, `gcp` and `kubernetes` (Azure keeps Cosmos); `registry/dataplane.py` and `registry/controlplane.py` stubs; an optional `postgres` readiness component (`runtime/status.py` Tier-2 append) reporting `postgres_unavailable`, `postgres_schema_drift`, `postgres_auth_missing` reason codes; the sweeper started and stopped with the composition lifetime.
- Owned files: `registration.py`, `registry/**`, `foundation/__init__.py`, `packages/adapters-postgres/tests/test_registration.py`; Tier-2 line in `runtime/status.py`.
- Must NOT touch: `runtime/builders/**` (if the seam cannot register a store without a builder edit, add a `[serial-after: PRP-87]` item and report it).
- Depends on: items 2-5.
- Acceptance criteria: criterion 9; API composed against the compose PostgreSQL with `NS_ENV=local` boots, `/readyz` ready, an authenticated catalog read and an audited admin write succeed; with the selector unset, `services/api/tests/runtime_api`, `runtime_routes`, `runtime_data` pass unchanged.
- Tests: `packages/adapters-postgres/tests/test_registration.py`, `tests/conformance/documents_security/test_composed_api_postgres.py` (marker `portable`).
- Pattern references: the PRP-87 Azure provider (`neurosphere_core.platform.azure.register`).

### Item 7 - Integration and close-out
- Deliverable: `.github/workflows/portable-conformance.yml` (calls `scripts/portable/run_conformance.py`, `workflow_dispatch` plus path-filtered pull requests, no `|| true`); `docs/runbooks/postgres.md` (settings, schema apply, TTL sweeper, what is OPEN) and its `mkdocs.yml` nav line; port inventory lines if Tier-2; rebase, Tier-3 regeneration; `changelog.d/PRP-89-postgres-foundation-catalog-and-security-stores.md`; completion note with env vars and the product check.
- Owned files: the workflow, the runbook, Tier-2 lines, this PRP file, Tier-3 files per reference section 2.
- Depends on: items 1-6.
- Acceptance criteria: validation gates pass; the portable workflow run is green on the PR.

## Cut line
Items 1-4, 6 and 7 are the minimum ship: the foundation, the conformance harness and the stores authorization depends on (catalog, policy, policy administration, revocation, audit, admin config) are never cut, and PRP-90 and PRP-91 build on them. Item 5 (review queue) may be descoped as a unit; what remains merges safely because no other item depends on it, and on a non-Azure platform the review-queue port then reports `platform_backend_missing` (PRP-85 `PortUnavailableError`) with a follow-up issue, never a silent Cosmos fallback. PRP-96 renders only settings that exist, and PRP-98's matrix shows the cut store as `disabled: platform_backend_missing`.

## Validation gates
```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q packages/adapters-postgres/tests tests/conformance packages/core/tests/catalog packages/core/tests/admin packages/core/tests/auth packages/core/tests/audit packages/core/tests/review_queue_cosmos packages/core/tests/stores_registry services/api/tests/runtime_api services/api/tests/runtime_routes services/api/tests/runtime_data services/api/tests/test_openapi_drift.py tests/security/authz
docker compose -f infra/compose/portable/postgres.yml up -d --wait
python scripts/portable/run_conformance.py --backend postgres
docker compose -f infra/compose/portable/postgres.yml down -v
python scripts/prp_status.py --check
python scripts/validate_planning.py
powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/hooks/verify-gates.ps1 -Mode full
```

## Migration and rollback
New installs only: the schema is created by `python -m neurosphere_adapters_postgres.schema --apply` before first start; there is no migration from Cosmos (OPEN). Turn off: leave the backend selector at its default (Azure/Cosmos); nothing in this PRP is reachable then. Revert: revert the PR; a PostgreSQL database created for testing is dropped with the compose fragment (`down -v`). Schema migrations are forward-only; each migration file is append-only once merged.

## Live and open gates
None run here. OPEN: RDS for PostgreSQL, Aurora PostgreSQL, Cloud SQL and AlloyDB runs; IAM database authentication (PRP-94 provides the token provider, the real run is operator-gated); performance at the original NFR scale (design section 9 item 7). Handed to PRP-98, which records them with PRP-64 and PRP-66.

## NOT building
Data-plane and control-plane stores; PostgreSQL search; row-level security; a SQL-backed audit search store; Cosmos-to-PostgreSQL data migration; Helm values or an in-cluster operator; backup and restore; native DynamoDB or Firestore adapters.

## Definition of Ready check
- [x] Every item has owned files declared
- [x] Every item has acceptance criteria and pattern references
- [x] Gates are executable commands, not intentions
- [ ] All clarification questions are decided, not guessed (D-1 and D-2 were decided by the owner 2026-11-16; rows 5, 6 and 7 are ASSUMPTIONS for plan approval; rows 5 and 6 are owner decision D-7 in PRP-85; PRP-85 and PRP-87 interface names must be confirmed against their merged text)

## Execution state
| Item | Status | Branch/worktree | Model | Evidence | Updated |
|---|---|---|---|---|---|
| 1 | merged | worktree-agent-a20d2dc2 + rework aba67bb9 | opus | 720fb84a, e4723729, 11451ca3, merge e945b23d; review CHANGES REQUIRED (unconditional delete racing an update) -> rework -> Haiku CONFIRMED; 624 passed, portable 73 passed, ruff, pyright 0, Snyk 0 medium+; asyncpg 0.32.0 Apache-2.0 (uv.lock, docs/licenses.md, ADR-0002) | 2026-12-12 |
| 2 | merged | ad147ac5 + follow-up a310d87c | sonnet | a6b9211d, 70130998, ad20f201, merges 46906f5f, 72a30791; review APPROVE (runner teardown rule and --list done as follow-up); 2026-12-12 | 2026-12-12 |
| 3 | merged | a84068c4 | opus | 4703e8b3, merge c34e3b49; review APPROVE (137 tests rerun, 3 mutations caught, two-pool stress); Cosmos twin green on the emulator | 2026-12-12 |
| 4 | merged | a8bb3cbf + rework aad37987 | opus | 4fd31e09, 18b9a8cc, 6cacddf7, merge 60e0eacf; review CHANGES REQUIRED (bare etags broke If-Match over HTTP; tampered row past the tail was omitted) -> rework -> Haiku CONFIRMED; Cosmos twin green, 1 strict xfail (the emulator returns bare etags) | 2026-12-12 |
| 5 | merged | ae3aef93 + rework a2426a51 | sonnet, opus rework | 4b1e0506, d4ec97d8, merge dbd93cb8; review CHANGES REQUIRED (late second resolve deleted another item marker) -> rework -> Haiku CONFIRMED | 2026-12-12 |
| 6 | merged | acdb0f8c + rework a3ddfd18 | opus | 3933895e, a6755ba7, 7ac90e63, 30eb529a, merge bdf80487; review CHANGES REQUIRED (audit search and export silently stopped after 20,000 records) -> rework -> Haiku CONFIRMED; `worker_documents` held back (clarification 20) | 2026-12-12 |
| 7 | merged | integration branch | orchestrator | workflow, inventory, ADR-0002 row 884001f5; runbook and changelog 0cb0dd3f; CI on 76e0cc1f: 36 passed, 2 skipped, 0 failed, including CodeQL and portable-conformance; follow-ups #528 to #531 | 2026-12-12 |

## Completion note (filled at ship)
- Date and PR: 2026-12-12, PR #525 (branch `prp-89-postgres-foundation`).
- Pins found (item 1): `asyncpg` 0.32.0, Apache-2.0, in `uv.lock`, `docs/licenses.md` and ADR-0002. `uv.lock` is unchanged.
- Provided names (for PRP-90, PRP-91, PRP-92, PRP-94 and PRP-98 authors):
  - `neurosphere_adapters_postgres`: `settings.load_postgres_settings(env)`; `pool.PgDatabase`; `collection.PgCollection`, `PgQuery` and `new_etag`; `errors.translating_pg`; `schema.table_for`, `apply_migrations` and `verify_schema`; `schema.documents.PostgresDocumentStore` and `PostgresLedgerStore`; `ttl.TtlSweeper`.
  - Stores in `foundation/`: `PostgresDocBackend`, `PostgresCatalogRepository`, `PostgresReviewQueue`, `PostgresPolicyRepository`, `PostgresPolicyAdminRepository`, `PostgresRevocationStore`, `PostgresAuditStore`, `PostgresAdminConfigRepository`.
  - Registration: `registry/{foundation,dataplane,controlplane}.py` behind the one entry point `registration.register(registry)`; shared helpers in `registry/composition.py`.
  - `neurosphere_core.platform.startup`: an adapter can register a startup step that the API waits for.
  - Conformance: suites are picked by file name, `tests/conformance/*/test_*_<backend>.py`; `run_conformance.py --list` shows them.
- What works on PostgreSQL: in the composed API, `authz`, `policy_store`, `revocation`, `catalog`, `audit`, `policy_admin` and `revocation_service` are `ok`. `/readyz` is 503 until PRP-90 and PRP-91 supply the rest.
- Deviations:
  1. Clarifications 11 to 20 changed the plan: no full `/readyz`, no `register_worker`, edits to the API composition seam, `worker_documents` held back.
  2. `registry/composition.py` and an internal table `ns_document_migrations` were added.
  3. Existing tests edited: `test_adapters_postgres_skeleton.py` (the stub now registers stores) and, in `services/workers/tests/worker_backends`, `test_backend_registry.py` and `test_write_target_entries_platform.py` (their fixture now runs with no adapter installed). No assertion about Azure changed and no golden changed.
  4. The audit table's `UPDATE`, `DELETE` and `TRUNCATE` triggers can be disabled by the table owner. `verify_schema` detects that and the hash chain remains the control.
  5. Reviews found 5 blocking defects, all fixed in one round each: an unconditional delete lost a race with an update (item 1), bare etags broke `If-Match` over HTTP and a tampered row past the audit tail was hidden (item 4), a late second resolve released another item's marker (item 5), and audit search and export silently stopped after 20,000 records (item 6).
- Descoped items: none. Item 5 was not cut.
- Cosmos twin (emulator, 2026-12-12): 55 checks passed. 1 is a strict expected failure, because the emulator returns etags without quotes (#528).
- OPEN gates:
  - RDS, Aurora, Cloud SQL and AlloyDB (PRP-98).
  - Token sign-in against a real server (PRP-94), and an encrypted connection to a real server (PRP-98).
  - Performance at full scale (PRP-98).
  - `verify-gates.ps1 -Mode full` was not run. The touched suites, ruff and pyright ran locally, and the full suite ran in CI.
- Env vars for the operator: `NS_POSTGRES_HOST`, `_PORT`, `_DATABASE`, `_USER`, `_SCHEMA`, `_SSLMODE`, `_AUTH`, `_PASSWORD` (local only), `_POOL_MAX`, `_STATEMENT_TIMEOUT_MS`, and `PGSSLROOTCERT` for the certificate authority file. See `docs/runbooks/postgres.md`. Tests only: `NS_PORTABLE_POSTGRES_REQUIRED`.
- Follow-up issues: #528 (etags on the local emulator), #529 (stored settings off Azure), #530 (update PRP-90, PRP-91 and PRP-92), #531 (non-blocking review findings), and a comment on #523 (an existing catalog test that fails on the emulator).
- Product check (can an operator configure and use it without editing files or calling raw APIs?): partly. A local installation needs environment variables and one schema command. A non-local installation cannot connect until PRP-94, and no non-Azure platform is complete until PRP-90 and PRP-91. Azure is unchanged.

### Acceptance criteria not met
- AC2 (a replace of a missing document is distinguishable from a stale one, for catalog, review queue, policy, admin config and the audit tail). Measured: `PgCollection` and the audit tail distinguish them. The catalog backend raises `DocPreconditionFailedError` and policy administration raises `policy_modified` for both, exactly as the Cosmos stores do. Target: distinguishable in every store. The criterion also asks for the same error as Cosmos, and the two conflict. Operator decision 2026-12-12: accepted. Follow-up issue: none, because matching Cosmos is the intended result.
- AC5 (`packages/core/tests/auth/revocation/test_fail_closed.py` passes against the PostgreSQL store). Measured: that file builds its own stores, so its cases were rewritten in `test_revocation_conformance_postgres.py` and `test_policy_revocation_failures.py`, and they pass. Every other part of the criterion is met. Target: the file itself. Operator decision 2026-12-12: accepted. Follow-up issue: none.
