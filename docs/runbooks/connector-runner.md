# Connector runner and the Coverage page

Status date: 2026-12-14. This runbook covers the generic `connector_runner` worker role and the
estate Coverage page (PRP-117). It is for the operator who enables the role and reads coverage, and
for the authors of connector PRPs. The ten estate connector packages are scaffolds: each is
`not_built` until its own PRP ships a body and a verification file. Nothing here claims that any
vendor is covered.

## What the role does

The role discovers every installed connector package through the Python entry point group
`neurosphere.connectors`. It loads the enabled `ConnectorConfig` documents the connector admin
routes store (see `docs/runbooks/connector-config.md`), runs each read connector on its own
interval with jitter, and writes one status document per config. A per-config lease means two
worker replicas never run the same config at once.

What it cannot do:

- **No run-now.** There is no way to start one config on demand. A run that fails because a
  dependency is unavailable (a reason ending `_unavailable` other than a credential or salt one,
  `dependency_transient` or `connector_unreachable`) is retried after the backoff, up to five times
  in a row. Any other failure, and a dependency that stays down, waits the full interval.
- **No hot reload.** The configs are read once at start. A change to a config, a salt or a
  descriptor applies after the worker restarts.
- **No write connectors.** A descriptor with mode `write` (`github_issues`) is never scheduled. Its
  status is `idle` with reason `write_connector_not_scheduled`. Write connectors run only through
  the action executor.
- **No content capture.** The runner passes `content_mode` off to every connector. Content paths
  exist only through PRP-103.
- **One active config per vendor kind.** A second active config of the same kind is refused with
  `connector_kind_exists`. One tenant per vendor is the rule today.
- **No claim for a `not_built` connector.** It never calls a vendor. Its row says `not_built` with
  the descriptor's reason.
- **It does not change the four shipped connector roles** (`gateway_poll`, `foundry_discovery`,
  `billing_export`, `azure_monitor_ai`) or `otel`. They keep their own roles and status.

## Enabling it

1. Put `connector_runner` in `NS_WORKER_ROLES` for the worker deployment (or use `all`, which
   includes it). With no enabled estate config the role logs one info line and idles. It reports
   no failure.
2. Set the optional variables below, then restart the worker.
3. Store the connector configs (next section).

This PRP does not change the Helm, Bicep or hosted role lists. PRP-109 and PRP-63 own those, so on
a hosted deployment the role stays off until they add it.

| Variable | Default | Bounds | Meaning |
|---|---|---|---|
| `NS_WORKER_CONNECTOR_RUNNER_TICK_SECONDS` | 15 | above 0, up to 3600 | How often the role looks for due configs |
| `NS_WORKER_CONNECTOR_RUNNER_JITTER_PERCENT` | 10 | 0 to 100 | Random delay added to each interval, as a percent of it |
| `NS_WORKER_CONNECTOR_RUNNER_MAX_CONCURRENCY` | 4 | 1 to 64 | Connector runs in flight at once |
| `NS_WORKER_CONNECTOR_RUNNER_LEASE_SECONDS` | 120 | 3 to 3600 | Lease lifetime; renewed every third of it while a run is in flight |
| `NS_WORKER_CONNECTOR_RUNNER_RUN_TIMEOUT_SECONDS` | 300 | above 0, up to 3600 | One run is cancelled after this long (reason `connector_run_timeout`) |
| `NS_WORKER_CONNECTOR_RUNNER_BACKOFF_BASE_SECONDS` | 30 | above 0, up to 3600 | Backoff after consecutive failures is base times 2 to the n |
| `NS_WORKER_CONNECTOR_RUNNER_BACKOFF_CAP_SECONDS` | 3600 | above 0, up to 86400, not below the base | Upper limit of that backoff |
| `NS_API_BASE_URL` | unset | a URL | Base URL of the NeuroSphere API the event sink posts to. `NS_WORKER_CONNECTOR_RUNNER_API_BASE_URL` also works and wins |

If `NS_API_BASE_URL` is unset, a connector that emits events fails closed with
`connector_credential_unavailable`. A value outside its bound stops the role at start.

Stores:

- Outside `NS_ENV=local`, the two new Cosmos containers `connector_status` and `estate_usage`
  (partition `/customer_id`) come from the infrastructure as code. The compose export already lists
  them. Create them before you enable the role.
- On PostgreSQL, migration `0002` creates the matching tables. Apply it with:

```bash
uv run python -m neurosphere_adapters_postgres.schema --apply
```

The PostgreSQL store classes for these two containers are not built here (PRP-90). On a platform
with no backend for them the role refuses to build with `platform_backend_missing`, and the API
reports the `admin_coverage` component as disabled.

## Configuring a connector

Create the config with the connector admin routes. The settings are checked against the
descriptor's setting map, so an unknown or out-of-bounds setting is a 422 with a JSON pointer and a
reason code. A kind whose descriptor does not list the deployment cloud in `supported_clouds` is
refused with `connector_cloud_unsupported`, and the runner skips it. Nothing is rerouted to another
cloud.

Reserved settings, accepted by every estate kind:

| Setting | Meaning |
|---|---|
| `interval_seconds` | Run interval. Not below the descriptor minimum, not above 7 days. The descriptor supplies the default |
| `producer_id` | Registered producer id (1 to 128 characters). Needed when the connector emits events |
| `source_id` | Source id used on events (1 to 128 characters). Needed when the connector emits events |
| `pseudonym_salt_uri` | Key Vault secret identifier of the pseudonym salt |
| `producer_vault_uri` | Key Vault secret identifier of the producer secret. Needed when the connector emits events |

Both Key Vault identifiers must be on the deployment cloud's vault host. Setting names that look
like secrets (`token`, `key`, `credential` and similar) are refused by the schema, so a vendor
value never sits in `settings`.

Pseudonymisation:

- User-level vendor data leaves the connector only as a catalog `person_id` made with HMAC-SHA256
  and a per-config salt. Vendor user ids, UPNs and emails are not stored.
- The salt must be a Key Vault secret of at least 16 bytes. With no salt, an unreadable salt or a
  short one, pseudonymisation fails closed with `connector_salt_unavailable`. There is no unsalted
  or shared fallback.
- Rotating the salt changes every pseudonym of that connector. Restart the worker to pick it up.

Credentials. The descriptor lists the credential kinds it accepts, and a config with another kind
is refused with `connector_credential_kind_unsupported`.

- `key_vault_secret`: the runner reads the secret through the worker's managed identity.
- `managed_identity`: the runner mints a token only for a scope the descriptor declares in its
  `token_scopes`. An undeclared scope is refused with `connector_scope_not_declared`. Any failure
  to get a token is `connector_credential_unavailable`. No token, scope or client id is logged or
  stored. Give `managed_identity_client_id` for a user-assigned identity. Leave it out to use the
  worker's system-assigned identity, which needs the vendor permissions granted to it. On AKS,
  leaving it out means the pod's workload identity, taken from `AZURE_CLIENT_ID`. The hosted
  profile has a system-assigned identity and grants it no vendor permission, and it does not run the
  `connector_runner`, `alerting` or `detections` roles.

A connector that emits events also needs a producer registered in the producer admin page. Without
one the posts are rejected (`events_rejected`).

## Network egress

The runner gives a connector one HTTP client and nothing else:

- https only, on the default port, with no user info in the URL.
- The host must equal one of the descriptor's `allowed_hosts` or be a DNS-label suffix of one.
  `api.example.com` matches an entry `example.com`; `evilexample.com` does not.
- The address is vetted (every resolved address must be public) and the connection is pinned to the
  vetted addresses. TLS still checks the original host name.
- A redirect to another host, or to http, is refused. Proxy environment variables are ignored.

A refusal is `egress_refused` and the state goes to `failing`. No URL or host is logged.

**This does not open the network.** Helm egress is by CIDR (`egressAllowlist`, empty by default).
The host list is an application control only. You must allow vendor egress separately in Helm,
Bicep or your firewall. This runbook makes no claim that a vendor is reachable.

## Reading the Coverage page

The admin console Coverage page (Admin, then Coverage, at `/admin/sources/coverage`) reads
`GET /api/v1/admin/sources/coverage`. It needs customer-level `config.manage`. Any other caller
gets 403 and a denial record. The answer is bounded (200 rows) and sorted by kind. Unknown coverage
and unknown lag are `null`, shown as unknown and never as 0.

| State | Meaning | What to do |
|---|---|---|
| `healthy` | The last run answered everything it expected | Nothing |
| `degraded` | A partial run, or a recoverable failure (fewer than three in a row) | Read the reason; fix the cause or wait for the next run |
| `rate_limited` | The vendor asked the runner to slow down | Wait. The runner backs off. Raise `interval_seconds` if it repeats |
| `failing` | A hard refusal, or three failures in a row | Fix the reason code (table below). Restart not needed unless you changed config |
| `stale` | The last run is older than three intervals (at least 2 hours). Reason `connector_runner_not_reporting` | The runner is not reporting: the role is not in `NS_WORKER_ROLES`, the worker is down, or another replica holds the lease. Check the worker |
| `awaiting_first_run` | An enabled config the worker has not run yet | Wait one tick. If it stays, check the role is enabled and the worker restarted after the config was stored |
| `disabled` | The config is switched off | Enable it with the connector routes, then restart the worker |
| `not_configured` | A built connector with no config | Create a config if you want this source |
| `not_built` | A scaffold, or a config whose kind is not installed. Reason is the descriptor's | No action. Not covered. The reason names the PRP that builds it |
| `idle` | Nothing to run: the cloud is unsupported or the connector is a write connector | Read the reason (`connector_cloud_unsupported`, `write_connector_not_scheduled`) |

Reason codes you will see:

| Reason | Action |
|---|---|
| `connector_not_installed` | The kind has no installed package. Install the image that has it, or retire the config |
| `not_built` | A scaffold. Wait for its PRP |
| `connector_cloud_unsupported` | The descriptor does not list this cloud. Nothing is rerouted. Retire the config |
| `config_outside_deployment` | The config does not belong to this deployment's customer or cloud. The runner skips it |
| `binding_unavailable` | The kind's binding module is missing or failed to import. The kind runs with the default create-only sink |
| `connector_salt_unavailable` | No salt, or one under 16 bytes. Set `pseudonym_salt_uri` to a long enough Key Vault secret |
| `connector_credential_unavailable` | The credential, token or API base URL could not be used. Check the Key Vault grant, the credential kind and `NS_API_BASE_URL` |
| `connector_scope_not_declared` | The connector asked for a token scope its descriptor does not declare. A code defect in the connector |
| `egress_refused` | The request left the allowed host list or failed vetting. Check `allowed_hosts` |
| `connector_unreachable` | A transport error to the vendor. Check network egress and DNS |
| `connector_run_timeout` | A run took longer than the run timeout |
| `rate_limited` | See the state above |
| `events_rejected` | The producer rejected the posts. Check the producer registration and its secret |
| `connector_lease_lost` | Another replica took the lease. The run wrote nothing. Usually transient |
| `connector_error` | An unclassified connector failure. The runner stores no error text; read the worker log by kind and config id |

## What a connector may write

Every sink applies the runner's tenancy and audit checks. A connector:

- may create only these entity types, as `draft`: `agent`, `model_deployment`, `grounding_source`,
  `tool`, `service` and `workload_identity`;
- may change only `external_labels` on a `grounding_source` and `attributes` on a
  `workload_identity`;
- may write only observed relations (for example `runs_as`, `entitled_to`, `depends_on`,
  `uses_model`, `grounded_by`, `reads`, `writes`, `invokes`, `delegates_to`) with provenance method
  `import` or `observed_access`;
- may never set or change approval, classification, sensitivity, ownership, grants, curation, or
  an edge a steward has curated or locked. A governed name nested anywhere in a value is refused.

A refusal is a 403 with reason `connector_governed_write_refused`. It does not echo the field or
the value, and nothing is written. If a connector hits it, that is a defect in the connector, not a
setting to change.

## For connector PRP authors

Registering a connector touches only the connector's own directory:

- The descriptor is an entry point in the package's `pyproject.toml`:
  `[project.entry-points."neurosphere.connectors"]`, with the entry name equal to the descriptor
  `kind`. A mismatch is refused.
- A kind that needs a target list, entity-field updates or edge upserts adds a `ConnectorBinding`
  module that an entry point in `neurosphere.connector_bindings` already names. The entry name must
  equal the kind. Never edit `connector_runner/**`.
- Allowed edits: `connectors/reference/<your dir>/**`, your own
  `docs/connectors/verification/<package-dir>.md` with its one nav line in `mkdocs.yml`, and a
  changelog fragment. Do not edit the root or workers `pyproject.toml`, `uv.lock`, any Dockerfile,
  `docs/licenses.md`, the stack pins, `tests/unit/connector_conformance/**`, `connector_config/**`
  or another connector's directory. A vendor SDK needs a serial lockfile item.
- Change the descriptor from `not_built` to `built` only together with the verification file. Copy
  `docs/connectors/verification/_TEMPLATE.md`, fill every heading with real text, and remove the
  `TODO(verification)` lines.
- Run the gate. It fails a built descriptor with a missing or incomplete verification file, and
  fails when the generated page is stale:

```bash
python scripts/connector_estate_check.py --check
```

- Regenerate the coverage page when you merge:

```bash
python scripts/connector_estate_check.py --write
```

The conformance suite enrols every discovered descriptor by itself, so adding a package needs no
test edit. The factories must build with fakes only, because the test socket guard fails any
non-loopback connect.

## Troubleshooting and rollback

| Symptom | Check |
|---|---|
| Role starts and logs only one info line | No enabled estate config is stored. Expected |
| Rows are `stale` | Is `connector_runner` in `NS_WORKER_ROLES`? Is the worker up? Is another replica holding the lease? |
| Rows stay `awaiting_first_run` | Restart the worker after storing the config. Check the containers exist |
| Role refuses to build with `platform_backend_missing` | The platform has no backend for the estate stores yet (PostgreSQL store classes are PRP-90) |
| A second config is refused | `connector_kind_exists`: retire or disable the first one |
| `failing` with `egress_refused` | The host is not in the descriptor's `allowed_hosts`. This is a connector change, not a setting |
| Vendor unreachable but state healthy elsewhere | Allow vendor egress in Helm, Bicep or the firewall. The runner does not do it |

Rollback:

- Leave `connector_runner` out of `NS_WORKER_ROLES` and restart. The role never starts. `all`
  is the only way it joins by default, and it idles with no estate config.
- Disable a config with `POST /api/v1/admin/sources/connectors/{config_id}/disable`, or retire it with
  `DELETE`, then restart the worker. A retired or deleted config no longer appears on the page.
- The ten scaffold packages are inert (`not_built`) and can stay installed. The two new containers
  hold only status and usage documents and do not affect other data.

Open: no vendor was called by the scaffolds or by this PRP. Each connector's live run is its own
PRP and is collected by PRP-136.
