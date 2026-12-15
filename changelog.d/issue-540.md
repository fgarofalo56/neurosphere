### Added
- Connector worker access (#540): `GET`, `POST` and `DELETE /api/v1/admin/sources/connectors/{config_id}/worker-access` report, grant and revoke the ingestion worker's access to a connector's domains. A grant writes a domain membership and a `viewer` role assignment for the worker principal through the identity admin service (audited, no wildcard). It needs customer-level `config.manage` and `policy.manage` on every domain of the connector, and the worker object id (`NS_WORKER_OBJECT_ID`) on the API. A revoke keeps domains another connector still names.
- The Connectors page grants worker access after a connector is created or enabled when the caller holds `policy.manage`, and shows "The ingestion worker has no access to <domain>." with a "Grant worker access" action when it is missing.

### Changed
- A Foundry discovery run that fails because the worker cannot reach its domain is recorded with the reason `worker_domain_access_missing` instead of `tick_error`.
- The First sources table shows a loading state while the source status loads; "status unavailable" now means the request failed.
