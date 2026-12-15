### Added
- Connector worker access (#540): `GET`, `POST` and `DELETE /api/v1/admin/sources/connectors/{config_id}/worker-access` report, grant and revoke the ingestion worker's access to a connector's domains. A grant writes a domain membership and a `viewer` role assignment for the worker principal through the identity admin service (audited, no wildcard). It needs customer-level `config.manage` and `policy.manage` on every domain of the connector, and the worker object id (`NS_WORKER_OBJECT_ID`) on the API. A revoke keeps domains another connector still names.
- The Connectors page grants worker access after a connector is created or enabled when the caller holds `policy.manage`, and shows "The ingestion worker has no access to <domain>." with a "Grant worker access" action when it is missing.

### Changed
- A Foundry discovery run that fails because the worker cannot reach its domain is recorded with the reason `worker_domain_access_missing` instead of `tick_error`.
- The First sources table shows a loading state while the source status loads; "status unavailable" now means the request failed.
- The `gateway_poll`, `billing_export` and `azure_monitor_ai` roles check, at the start of every tick, that the ingestion worker has access to each domain of their connector. When it does not, no events are posted and the run is recorded as failed with the reason `worker_domain_access_missing` (before, events were silently dropped by the catalog projection while the run reported success). The catalog projection logs a count-only warning (no ids) at the 1st, 2nd, 4th, 8th... out-of-scope drop.
- `GET /api/v1/admin/system/status` carries `ingestion` (`ok`, `no_data` or `failing`, with a reason code) and `attention`, derived from the stored connector run statuses; the first-run checklist gains the item `ingestion.sources`. `/readyz` is unchanged.

### Fixed
- Worker access (#540 review follow-ups): a revoke refuses (409 `connector_list_truncated`) instead of acting on a possibly truncated connector list; a grant answers 403 `worker_assignment_spans_unmanaged_domains` before any write when the worker's shared assignment names domains the caller cannot manage.
