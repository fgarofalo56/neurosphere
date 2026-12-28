# Connector configuration with credential references

The connector configuration API (PRP-42) lets an administrator configure the data-collection roles
(APIM gateway polling, Foundry discovery, billing export, and an OTel record) without setting 15 or
more `NS_GATEWAY_POLL_*`, `NS_FOUNDRY_DISCOVERY_*` and `NS_BILLING_EXPORT_*` variables per profile.
The worker roles read the stored configuration at startup; the environment stays the fallback.

A credential is stored as a **reference**, never a value: a Key Vault secret URI or the client id of
a managed identity. The roles that post to ingest (`gateway_poll`, `billing_export`) read their
producer secret from Key Vault at startup with the workload identity. Nothing secret is stored,
logged or returned.

For a hosted deployment that shows the tenant it runs in, follow `docs/deploy/hosted-real-tenant.md`.

On AWS, Google Cloud and Kubernetes the reference names a secret in that platform's store instead:
`aws_secrets_manager`, `gcp_secret_manager`, `kubernetes_secret` or `vault_kv`. The list route returns
the kinds the deployment can read in `credential_kinds`, and the page offers only those. Any other
kind is refused with `credential_kind_not_enabled` when it is saved. If a stored configuration still
has one (after a move to another platform, for example), the role idles with
`credential_reference_invalid`. `docs/runbooks/workload-identity.md` covers the stores and their
allowlists. Connectors that need a managed identity (`foundry_discovery`, `otel`) and the estate
connectors take Azure references only, so they cannot be configured off Azure.

## 1. Routes

All routes are under `/api/v1/admin/sources/connectors` and need **customer-level**
`config.manage` (held on the customer-control domain). A domain admin gets 403
`customer_scope_required`.

| Method | Path | Notes |
|---|---|---|
| POST | `` | create; 201 with `ETag`; `warnings` may list `producer_not_in_store` |
| GET | `?connector_kind=` | list |
| GET | `/{config_id}` | read, `ETag` |
| PUT | `/{config_id}` | replace, `If-Match` required |
| POST | `/{config_id}/enable`, `/{config_id}/disable` | `If-Match` required |
| DELETE | `/{config_id}` | retire (kept for audit), `If-Match` required |

The body is the `admin/v1` `ConnectorConfig`: `connector_id`, `connector_kind`
(`gateway_poll`, `foundry_discovery`, `billing_export`, `azure_monitor_ai`, `otel`), `domain_ids`, bounded scalar
`settings`, `credential` and `enabled`. One active configuration per kind.

A body the worker would refuse is a 422 with a field pointer and nothing is stored (for example a
`billing_export` without `manifest_blob` or `export_folder`). Also refused: a secret-like setting name, nested
settings, a URL with userinfo or a query string, a Key Vault URI of the other cloud, and a
credential of the wrong kind (`gateway_poll` and `billing_export` need `key_vault_secret`;
`foundry_discovery` and `otel` take `managed_identity`, recorded and reported as
`credential_not_applied`). Settings per kind:

| Kind | Settings |
|---|---|
| `gateway_poll` | `api_base_url` (required), `interval_seconds`, `window_seconds`, `lookback_seconds`, `batch_size`, `producer_id`, `source_id`, `metrics_app_id`, `allow_unverified_government`, `managed_identity_client_id` |
| `foundry_discovery` | `projects` (`resource/project,...`, required), `interval_seconds`, `max_items`, `max_pages`; exactly one domain |
| `billing_export` | `storage_account_url`, `container`, `api_base_url` (all required), exactly one of `manifest_blob` and `export_folder`, `meter_categories`, `basis`, `interval_seconds`, `batch_size`, `producer_id`, `source_id`, `managed_identity_client_id`; exactly one domain; Commercial only |
| `azure_monitor_ai` | `workspace_ids` (1 to 4 GUIDs, required), the guards `interval_seconds`, `window_seconds`, `lookback_seconds`, `overlap_seconds`, `max_queries_per_tick`, `max_events_per_tick`, `batch_size`, `app_role_names`, `read_foundry_requests`, `allow_unverified_government`, `producer_id`, `source_id`, `api_base_url`, `managed_identity_client_id`; exactly one domain; credential `key_vault_secret`; see `docs/runbooks/azure-monitor-ai-telemetry.md` |
| `otel` | `producer_id`, `source_id` (stored and validated; nothing consumes it yet) |

### Billing export location and category filter

`manifest_blob` is the full blob path of one run's `manifest.json`. It is read as written, so
someone has to change it each month.

`export_folder` is `<directory>/<exportName>` inside the container. The reader expects the layout
Cost Management writes,
`<folder>/<YYYYMMDD-YYYYMMDD>/<RunID>/manifest.json`
(<https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-improved-exports#faq>),
and on each run takes the newest closed month and, within it, the manifest written last. A month
is closed five full UTC days after it ends, because the first amount stored for a day is kept.
Until a closed month exists the run succeeds with reason `no_closed_month`. Setting both
`manifest_blob` and `export_folder` is refused (`billing_export_location_conflict`). A folder
listing over 50,000 blobs fails with `export_folder_too_large`.

A file written before those five days are over is ignored, however new it is. Use an export that
writes the finished month on or after the 6th (UTC): a monthly export of last month's costs
scheduled for then, or `Export selected dates` run by hand for the whole month. A run over part
of a month is ignored, and a daily month-to-date export may never write a file late enough.

Only the newest closed month is read. If the worker is down for more than a month, the months in
between are not filled in later; read each one with `manifest_blob`.

`meter_categories` is a comma-separated list matched exactly, ignoring case, against the
`meterCategory` column. Rows in other categories are not stored and are counted as
`rows_filtered_by_category`. The completeness check against the manifest still counts every row.
If the file has no such column the run fails with `meter_category_column_missing` and stores
nothing. Without the setting every row is stored. A misspelled category is not an error: the run
succeeds with 0 stored, so check `rows_filtered_by_category`.

Nothing is stored from an export with a missing partition or a row count that differs from its
manifest. The run reports `incomplete_export` and is tried again.

Gateway registrations stay in their own registry (`POST /domains/{d}/gateways`); a `gateway_poll`
config only selects which domains are polled. When `producer_id` is set, the config is checked
against the producer in the admin store: wrong cloud, a missing source or the wrong source kind
(`gateway` for polling, `billing` for billing export) is a 422; a producer that is not in the store
(for example a file-based one) is accepted with the warning `producer_not_in_store`.

Every change is audited on the customer chain `<customer>.admin-config` (`connector.create`,
`connector.replace`, `connector.enable`, `connector.disable`, `connector.retire`). The audit
records hold no setting value and no reference.

## 2. Key Vault role assignment (operator step)

Grant the **worker identity** the `Key Vault Secrets User` role on the vault that holds each
producer secret. The vault suffix must match the deployment cloud (`vault.azure.net` for
Commercial, `vault.usgovcloudapi.net` for Government). The secret is read with
`GET https://<vault>/secrets/<name>?api-version=7.4` over REST; there is no Key Vault library
dependency. If the read fails (403, 404, timeout) the role fails with
`connector_credential_unavailable`; no URI or value appears in any message or log line.

## 3. Restart to apply

A stored config is read when a worker role starts. There is no hot reload: after a change, restart
the workers (or the connector roles).

## 4. Environment fallback and rollback

| Variable | Meaning |
|---|---|
| `NS_WORKER_CONNECTOR_CONFIG_SOURCE` | `auto` (default): stored wins per kind, else the environment. `env`: ignore the store (rollback switch). `store`: ignore the environment. |
| `NS_WORKER_CONNECTOR_CONFIG_TIMEOUT_SECONDS` | Bound of the store read and of each Key Vault read (default 10). |

- No stored config for a kind: the role uses the environment.
- The store cannot be read (unreachable, slow, throttled or refusing): the role reads it four
  times, waiting 1, 2 and 4 seconds, and logs `connector_config_store_unavailable`. If the
  environment has settings for the kind, the role then runs on them until the next restart.
  Otherwise (and always with `source=store`) the role goes to `backoff` with reason
  `ConnectorStoreUnavailableError`, readiness is false, and the supervisor rebuilds it (waits of
  up to 60 seconds) until the store answers. No restart is needed, other roles are not affected,
  and the source status is not set to `not_configured`.
- A missing `admin_config` container or a stored row that fails validation is not retried: the
  role uses the environment, with the same log line.
- A stored config with `enabled=false`: the role idles and does **not** fall back to the
  environment for that kind.
- A stored value cannot widen a Government guard: `billing_export` in Government still fails with
  `billing_export_cloud_unsupported`, and gateway metrics are still skipped.

Rollback: set `NS_WORKER_CONNECTOR_CONFIG_SOURCE=env` and restart. Stored documents are inert.

## 5. Known limits

- Real-tenant mode of the hosted deployment turns the connector roles on (PRP-139; `azure_monitor_ai` joined in PRP-141; see
  `docs/deploy/hosted-real-tenant.md`). The Helm profiles still do not run them; local proof uses
  emulators and in-memory twins. A real Key Vault read with stored config is an OPEN live gate.
- `foundry_discovery` authenticates with `DefaultAzureCredential`; its token provider takes no
  client id, so a `managed_identity` credential is recorded but not applied.
- The stored credential must be non-null: the shipped Cosmos twin of the store cannot read back a
  document whose null members were dropped on write (PRP-65 follow-up).
