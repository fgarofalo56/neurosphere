# neurosphere-connector-github-issues

Write connector for the `ticket_create` action kind (kind `github_issues`, mode `write`, PRP-133).
It is reached only through the action executor; the connector runner never schedules it.

What it does, per `docs/connectors/verification/github-issues.md`:

- `dry_run` returns the diff unchanged after checking it is exactly the rendered ticket
  (`neurosphere_core.incidents.ticketing.plan_from_diff`), for the configured repository and
  host, with the ticket digest as `target_version`.
- `apply` creates the issue with the approved title and body and records the number under the
  ticket marker before returning (`version_after` is `issue-<n>`).
- `verify` reads the issue back by number and compares title, body digest, labels and state.
- `rollback` comments that the issue was created in error and closes it (`not_planned`). It
  never deletes an issue.

Settings are `NS_TICKETS_GITHUB_*` (see `docs/runbooks/incidents.md#tickets`). The token is read
per call from Key Vault by the worker's managed identity; it never appears in a setting, intent,
log or audit record. Government deployments do not register the connector.

`python -m neurosphere_connector_github_issues.live_check` is the operator gate for the live run
(PRP-136): it refuses without `NS_LIVE_APPROVED=1`, a budget statement, a named private test
repository and an operator handle, and performs no call itself.

Tests: `uv run pytest -q connectors/reference/github-issues` (fake GitHub over
`httpx.MockTransport`, synthetic data only).
