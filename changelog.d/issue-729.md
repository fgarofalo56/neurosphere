### Fixed
- A refused action ends as `failed` with its reason and is never retried. Before, a refused proposal of a new capture policy stayed `executing` and the worker picked it up again about three times a second. Intents an older release left in that state end on the first pass after the upgrade.
- Transient failures during execution are retried after 5 seconds, doubling to 5 minutes, at most 15 times; then the intent fails with `retry_budget_exhausted`. An applied change that can no longer be read back is rolled back.
- While execution is switched off for a customer, the actions worker checks each waiting intent at most every 30 seconds instead of continuously.
- Validation of a governance change now fails with `worker_scope_denied` when the worker could not apply it, instead of failing after approval (#732).
- The hosted Bicep and the local compose stack set `NS_WORKER_OBJECT_ID` on the API as well as on the workers. Without it every governance change was refused `worker_scope_unavailable` (#731).
- A capture policy, agent version or binding changed by an approved action carries the id of the approval's audit record, not of the decision (#435).
- Rolling back a policy publish turns off only the bindings that publish created, and no rollback writes outside the intent's domain (#437).

### Security
- An approved `ticket_create` action is refused when its maker no longer holds `incident.manage` at approval or at execution (#652).
