# neurosphere-connector-github-copilot

Estate connector for GitHub Copilot (kind `github_copilot`, mode `read`, github.com, Commercial).
Everything it reads is listed in `docs/connectors/verification/github-copilot.md`.

Covered, as counts only:

- seats: the organization seat listing (`read:org`, public preview) reduced to assigned seats, seats
  by plan, pending cancellations and seats with activity in 28 days (a lower bound: IDE telemetry
  must be on). Assignee ids are pseudonymized in memory; logins, names and emails are never read.
- usage metrics: the organization 28-day report reduced to daily active, weekly active and
  monthly active users and interaction counts. The days still open are skipped. A 204 is "no
  report", never zero.

Not covered: audit events (`copilot.*` events cover seat and policy administration only, and the
endpoint details are unverified, OPEN), per-user reports, enterprise-level reports, GitHub
Enterprise Server and GHE.com, any prompt, chat or code content. The connector never calls a write
endpoint. Coverage is always reported as partial.

Enable: create a connector config of kind `github_copilot` with the setting `organization` and a
`credential` that references a Key Vault secret holding a token with `read:org` from an
organization owner, and the "Copilot usage metrics" policy set to "Enabled everywhere". The live
run needs `NS_LIVE_APPROVED=1` and is handed to PRP-136 (`live_check.py` only prints the OPEN list).
