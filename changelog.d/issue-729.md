### Fixed
- A refused action ends as `failed` with its reason and is never retried. Before, a refused proposal of a new capture policy stayed `executing` and the worker picked it up again about three times a second. Intents an older release left in that state end on the first pass after the upgrade.
- Transient failures during execution are retried after 5 seconds, doubling to 5 minutes, at most 15 times; then the intent fails with `retry_budget_exhausted`. An applied change that can no longer be read back is rolled back.
- While execution is switched off for a customer, the actions worker checks each waiting intent at most every 30 seconds instead of continuously.
