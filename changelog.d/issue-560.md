### Added
- `NS_LIFECYCLE_POLICY_JSON` carries the retention policy as inline JSON text, for a platform that gives a process settings but no files. Set it or `NS_LIFECYCLE_POLICY_FILE`: with both set the policy loads as unset (`ambiguous`). The hosted template sets it when the new parameter `interactionContentRetentionDays` is above 0 (deploy flag `--interaction-content-retention-days`, default 0, needs `governanceProfile` north-star). Until now a hosted site had no way to opt in to keeping prompt and response bodies, so the interaction explorer could not be turned on there (#560).

### Changed
- `GET /api/v1/sandbox/status` answers 200 with `available: false` and reason `sandbox_not_in_deployment` on a deployment that has no sandbox (any `NS_ENV` but `local`). It used to answer 503. A local stack that never ran the sandbox seed gets the same answer with reason `sandbox_not_seeded`. The entity and reset routes answer 404 in both cases. The header drops the "Sandbox mode" switch, a sandbox mode left on in the browser is turned off, and the Sandbox page says the sandbox is not available in this deployment (#560).
- `GET /api/v1/finops/domains/{domain}/forecast` answers 200 with `available: false` when no forecast can be made, with reason `no_cost_history` (no cost recorded in the window) or `price_version_unresolved`. It used to answer 409. `price_version_id` is null in that answer, and an available forecast must still cite its price version (#560).
- The hosted navigation walk fails on any 5xx answer, and `nav-expectations.json` can no longer list one as allowed. The four 503 and 409 allowances it held are gone (#560).

### Fixed
- The hosted template gives the API the quarantine storage settings and a blob reader role on the quarantine container. Only the workers had the settings, so `/admin/quarantine` answered 503 `quarantine_unconfigured` (#560, #511).
- Briefing layout: the "All pages" button is no longer drawn over the "Domain" label. The top bar folds to a second row when it is full, the header controls stay together, and a long account label is cut with an ellipsis (#560).
- Switching layout no longer leaves the page scrolled with the header out of view. It showed in the Map and Console layouts (#560).
- `seed-access --grant` used a Storage Blob Data Contributor role id that does not exist, so it stopped with `RoleDefinitionDoesNotExist` (#560).
- The hosted deploy's `register` step says why the Cosmos copy of the ownership register was refused and how to refresh it. It used to print only `ForbiddenError` (#560).
