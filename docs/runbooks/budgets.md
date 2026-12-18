# Budget alerts and cap proposals

Status date: 2026-12-18. This runbook covers PRP-115: how a stored spend budget is evaluated
against the cost ledger, which notifications it raises, how a person proposes a cap change from a
crossed cut-off, and what is not done yet. Everything here is built and tested locally. A real
delivery to a customer webhook and a real gateway cap change are OPEN (PRP-136, gate G17).

## What a budget is

A budget is a `SpendBudget` admin config document (see `docs/runbooks/platform-config.md`): a
domain, a period (monthly, quarterly or annual, on UTC calendar boundaries), an amount and currency
as a decimal string, thresholds in percent and an optional `tags_filter`. The evaluation reads the
cost ledger for that domain and period and gives one of three states.

| State | Meaning |
|---|---|
| `ok` | Spend is known. `percent`, `crossed` thresholds, `coverage` and a projection are given. |
| `no_data` | Nothing is recorded for the period. This is never reported as zero spend. |
| `not_evaluable` | The budget cannot be evaluated, with a `reason` such as `ledger_has_no_tags`. |

Rules that matter when reading a number:

- Unpriced or unknown ledger rows are not counted as zero. When some rows are unresolved the spend
  is a lower bound and the page says "at least".
- Spend in a different currency from the budget is ignored and counted, never converted.
- Only a `tags_filter` with the single key `cost_center` can be evaluated, because the ledger
  stores no other tags. Any other key gives `not_evaluable` with reason `ledger_has_no_tags`.
- The projection is a straight run-rate. It is labelled "run-rate projection", shows the days of
  data behind it and is not given with fewer than seven days.
- The highest threshold of a budget is its cut-off threshold.

The domain id on a budget is the canonical id (`<cloud>:<customer>:<source>:domain:<slug>`), the
same format the ledger stores, so the match is exact and needs no mapping.

## The worker role

Role `budget_eval` (list it in `NS_WORKER_ROLES`) runs one tick every
`NS_BUDGET_EVAL_INTERVAL_SECONDS` (default 900, allowed 60 to 86400). Each tick lists the
customer's budgets, evaluates each one and publishes through the notification publisher:

| Event class | Sent |
|---|---|
| `budget_threshold_crossed` | Once per budget, period and threshold. Severity high at the cut-off, otherwise medium. |
| `budget_projection_exceeds_limit` | Once per budget and period, when the labelled projection is above the limit. |
| `budget_not_evaluable` | Once per budget, period and reason. Severity low. |

"Once" is the outbox de-duplication key with a window of one full period. A second tick, a restart
or a second replica sends nothing new, and a new period starts new keys. This depends on the
outbox keeping a row at least as long as its window (issue 571, fixed by PR 572). Subscribers are
resolved by domain and must hold `data.read` there, so a budget of one domain is never announced to
a subscriber of another.

The role needs the documents and aggregate store ports and a notification publisher. If any is
missing it refuses to start with a named error instead of running idle. A budget document that does
not validate, an evaluation that raises or a publish that fails is logged by reason code
(`budget_invalid`, `budget_evaluation_failed`, `budget_publish_failed`), never with the document or
an amount, and the tick carries on with the next budget. If the budget store cannot be read the
tick logs `budget_store_unavailable` and publishes nothing.

The worker only alerts. It never imports the action service, and nothing it does can change a cap.

## Status routes

`GET /api/v1/finops/budgets` and `GET /api/v1/finops/budgets/{budget_id}/status` return the
evaluation. Both need `data.read` on the budget's domain. The list contains only budgets the
caller may read. A status read of a budget the caller may not read answers 404 `budget_not_found`,
the same as an unknown id, and records a denial. The list is paged by `limit` (1 to 100) and
`cursor`, and says `truncated` when more budgets are stored than one scan reads. If the ledger is
not configured the routes answer 503 `ledger_unconfigured`.

The page `/admin/pricing` shows the status above the budget table: a progress bar with a text
label (so the state is not colour only), spent, limit, crossed thresholds, coverage, the labelled
projection and the not-evaluable reason.

## Proposing a cap change

When the cut-off threshold is crossed and the caller holds `action.propose` on the budget's domain,
the page offers "Propose cap change". The route is
`POST /api/v1/finops/budgets/{budget_id}/cutoff-proposal` with a grant id, a whole percentage from
1 to 95 and an idempotency key.

- It re-evaluates the budget at that moment and answers 409 `cutoff_not_crossed` if the cut-off
  is not crossed. The result is recorded as the passed prerequisite `budget_cutoff_crossed`.
- It reads the grant's live limits and reduces every one by the chosen percentage. A budget is
  money and a grant cap is tokens: no conversion between them is assumed. The person chooses the
  percentage.
- It drafts a `budget_cap_change` intent through the same action plane as every other action, with
  the caller's own identity. Validation, confirmation, a second person's approval and the executor
  follow as usual. The API never applies a change, and the author cannot approve their own draft.
- The generic draft route stays the approval-gated cap change from PRP-34, so a cap cut here can
  later be raised or restored there. Only this route attaches the server-made
  `budget_cutoff_crossed` evidence; a generic draft cannot carry it.
- On Government the gateway is advisory only. A draft is recorded but cannot be confirmed.

## What is not done

- The live grant cap reader is not bound. The route reads it from `app.state.budget_cap_reader`
  and without one answers 409 `grant_cap_read_unavailable`. It does not invent a version or a
  limit. Binding it needs a read of the gateway fragment and its ETag, which needs the manage gate
  (G17, PRP-136). Tests use a fake reader and a fake connector.
- The budget state is checked when the proposal is drafted, not again when the executor applies
  it. The target version is rechecked by the connector at validation and at apply, so a gateway
  that moved since is refused, but a budget that fell back under its cut-off in the meantime is
  not detected at apply. Adding that check needs a change in the action executor and is a
  follow-up.
- Enforcement by an automatic cut-off does not exist and is not planned here: a person proposes
  and a second person approves.

## Policy rule

The policy engine has a `budget` rule kind (`governance/policy/rule_plugins/budget.py`) with
parameters `budget_record_id`, `threshold_percent` and `on_breach` (`alert` or
`propose_cap_change`). It yields a finding when the budget's spend reaches the threshold and the
finding clears on rollover. It is available only when the deployment has a Cosmos client; the
plugin reads the database name from `NS_STORE_DATABASE` (default `neurosphere`) and the ledger
container `cost-ledger`. Without a client the kind is reported as `unavailable_in_deployment`.

## Checks

- `uv run pytest -q packages/core/tests/finops_budget_eval`
- `uv run pytest -q services/workers/neurosphere_workers/budget_eval`
- `uv run pytest -q services/api/tests/finops_budgets_api`
- `uv run pytest -q tests/integration/finops`
