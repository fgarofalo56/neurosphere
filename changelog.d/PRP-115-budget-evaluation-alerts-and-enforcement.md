### Added
- Budget evaluation against the cost ledger (`neurosphere_core.finops.budget_eval`): spend to date, percent, crossed thresholds, coverage, a labelled run-rate projection, and `not_evaluable` or `no_data` states instead of zero (PRP-115).
- Worker role `budget_eval` publishes `budget_threshold_crossed`, `budget_projection_exceeds_limit` and `budget_not_evaluable` once per budget, period and threshold through the notification service. Setting: `NS_BUDGET_EVAL_INTERVAL_SECONDS`.
- `GET /api/v1/finops/budgets` and `/{budget_id}/status`, scoped by `data.read` on the budget's domain.
- `POST /api/v1/finops/budgets/{budget_id}/cutoff-proposal` drafts a `budget_cap_change` intent for approval by a second person; nothing is applied by this route. The generic draft route stays the approval-gated cap change, so a cut cap can be raised again.
- `budget` policy rule kind (available when the deployment has a Cosmos client), budget status panel and a "Propose cap change" dialog on the pricing page, runbook `docs/runbooks/budgets.md`.

### Changed
- The live grant cap reader for proposals is not bound yet; the route answers 409 `grant_cap_read_unavailable` until it is (gate G17).
