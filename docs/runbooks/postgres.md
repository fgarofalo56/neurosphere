# PostgreSQL stores on AWS, GCP and Kubernetes

Azure deployments use Cosmos DB and need nothing from this page. On the other platforms
(`NS_PLATFORM` set to `aws`, `gcp` or `kubernetes`) the stores below run on PostgreSQL.

## What works today

| Area | On PostgreSQL |
|---|---|
| Catalog and its relationships, catalog review queue | yes |
| Access policy and policy administration, revocations | yes |
| Audit chain and audit search, admin configuration | yes |
| Cost ledger, aggregates, outbox, checkpoints, prices, ingestion markers | yes |
| Interaction index, capture policies, notification outbox, connector status and usage | stores only |
| Actions, human review, recommendations, evaluation, reports, MCP and gateway registries, search | no (PRP-91) |
| Worker roles `ingestion`, `projections`, `aggregates` | yes |
| Every other worker role | no: the worker exits with `platform_backend_missing` |

Limits that follow:

- **`/readyz` stays at 503 on these platforms** until the PostgreSQL stores of PRP-91 exist.
- **Only a local installation can connect.** Outside `NS_ENV=local` a database password is
  refused, and the token sign-in that replaces it arrives with PRP-94. Until then the API, the
  workers and the schema command stop with `postgres_auth_missing`.
- **Interaction capture stays off.** There is no content store for encrypted interaction
  bodies outside Azure, so the capture and explorer areas report `platform_backend_missing`,
  and the lifecycle role registers no `interaction_content` target.
- **Notifications are not delivered.** Channel credentials are read from Key Vault, so the
  `notifications`, `budget_eval`, `alerting`, `connector_runner`, `detections` and
  `foundry_discovery` roles refuse to start.

## Workers

Run only the roles that are served, for example:

```bash
NS_WORKER_ROLES=ingestion,projections,aggregates uv run python -m neurosphere_workers.runtime
```

A role list with any other role makes the whole process exit. `ingestion` also needs the Kafka
and object store settings of `docs/deploy/portable-streaming-and-objects.md`. Workers do not
check the schema at startup and run no expiry sweeper: apply the schema first, and expired rows
are removed by the API's sweeper.

Outbox entries become visible to the projections five seconds after they are written, as on
Cosmos DB. A write that would take longer than four seconds is cancelled and retried.

PostgreSQL 18 is the minimum version. The automated checks run on 18.7.

## Settings

| Variable | Default | Notes |
|---|---|---|
| `NS_POSTGRES_HOST` | none, required | host name or address only, never a connection string |
| `NS_POSTGRES_PORT` | `5432` | |
| `NS_POSTGRES_DATABASE` | none, required | the database must exist |
| `NS_POSTGRES_USER` | none, required | |
| `NS_POSTGRES_SCHEMA` | `neurosphere` | lower-case letters, digits and underscores |
| `NS_POSTGRES_AUTH` | `token` | `password` is accepted only when `NS_ENV` is `local` |
| `NS_POSTGRES_PASSWORD` | none | accepted only when `NS_ENV` is `local` |
| `NS_POSTGRES_SSLMODE` | `verify-full`, or `prefer` when local | outside local, anything weaker than `require` is refused |
| `NS_POSTGRES_POOL_MAX` | `10` | connections per process |
| `NS_POSTGRES_STATEMENT_TIMEOUT_MS` | `15000` | |

`verify-ca` and `verify-full` read the certificate authority file that `PGSSLROOTCERT` names.

Leave `NS_AUTH_POLICY_CONTAINER` at its default. Table names come from the migrations, so a custom
container name is refused with `postgres_config`.

## Create the schema

The schema is never created or changed by the API. Apply it before the first start and after every
upgrade:

```bash
uv run python -m neurosphere_adapters_postgres.schema --apply
```

The command is safe to repeat and safe to run from two places at once. It reads `NS_ENV` and the
settings above. To compare the shipped migrations with the declared containers without a database:

```bash
uv run python -m neurosphere_adapters_postgres.schema --check
```

Migrations only go forward. There is no migration from an existing Cosmos DB installation.

Run `--apply` with the role that should own the tables. The owner can disable the triggers that
protect the audit table, so in production give the API a different role that has only the rights to
read and write rows.

## Try it locally

```bash
docker compose -f infra/compose/portable/postgres.yml up -d --wait
```

This starts a throwaway database on `127.0.0.1:55432`. Its user, password and database are all
`postgres`, and it keeps no volume. To run the store checks against it:

```bash
uv run python scripts/portable/run_conformance.py --backend postgres
```

The runner starts the database when it is not running and removes only what it started. With
`--list` it shows the suites it knows.

## Startup and failures

At startup the API compares the database with the shipped migrations, then starts the sweeper. The
result is the readiness step `postgres`, and the API must be restarted after the cause is fixed.

| Reason | Meaning | What to do |
|---|---|---|
| `postgres_config` | a setting is missing or not allowed | read the setting named in the log |
| `postgres_auth_missing` | token sign-in is selected and no token provider exists | expected until PRP-94 |
| `postgres_unavailable` | the database cannot be reached or refuses the login | check host, network, role and rights; a missing `PGSSLROOTCERT` file also shows up here |
| `postgres_schema_drift` | migrations are missing, unknown or changed, or an audit trigger is missing, disabled or altered | run `--apply`; if it still fails, compare the release with the database before anything else |
| `platform_backend_missing` | the area has no PostgreSQL store yet | see "What works today" |

While the database is down, access is denied rather than allowed: an unreadable policy or
revocation store is treated as an outage.

## Expired rows

Some rows, such as revocations, carry an expiry. An expired row stops being visible at once. A
background sweeper in each API process deletes expired rows every minute, at most 500 per table per
pass. It only frees space, so a stopped sweeper is not a security problem. A failed pass is logged
as `TTL sweep failed`.

## Audit records

The database refuses to update, delete or truncate audit records. Someone with owner rights can get
around that, which is why every record is also part of a hash chain: verification reports changed,
missing and misplaced records. A record past the end of the chain whose content and hash were both
rewritten cannot be detected, on PostgreSQL or on Cosmos DB.

Audit search reads each chain from its newest record backwards. Very long chains make old pages and
large exports slow, but nothing is left out.

## Not proven yet

- Amazon RDS, Aurora, Cloud SQL and AlloyDB (PRP-98).
- Token sign-in against a real server (PRP-94).
- An encrypted connection to a real server, and performance at full scale (PRP-98).
- Backup and restore (PRP-98).
