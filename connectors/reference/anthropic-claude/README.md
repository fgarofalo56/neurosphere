# neurosphere-connector-anthropic-claude

Estate connector for Anthropic Claude (kind `anthropic_claude`, mode `read`, `api.anthropic.com`,
Commercial). Everything it reads is listed in `docs/connectors/verification/anthropic-claude.md`.

Covered, as counts and metadata only:

- usage and cost: daily tokens, requests and USD cost by model from the Usage and Cost Analytics
  API (beta). A day is emitted only once `data_refreshed_at` has passed its end; a day with no rows
  gets no report, never a zero. The `actor` dimension is never requested.
- inventory: workspaces (as `service` drafts) and API keys (as `workload_identity` drafts) with ids,
  names, status, type, scope, created and expiry times, and a pseudonymized creator and principal.
  No key value or key hint is read. Claude Console organizations only.
- Claude Code: daily organization-level sessions, lines added and removed, commits, pull requests,
  tool accept and reject counts, tokens and estimated cost by model, and a distinct-actor count.
  Per-actor records are reduced in memory; emails and key names never leave the call.
- compliance (opt-in, `compliance_enabled: true`): daily Activity Feed counts by activity type and
  a distinct-user count.

Not covered: Claude Code used through claude.ai subscription sign-ins (the Claude Enterprise
Analytics API is not verified, OPEN), per-event audit records, any prompt, response, file or
transcript content (the Compliance API content endpoints are never called), Claude Platform on AWS
and Claude Models on Google Cloud, a workspace-level usage split, and revisions the vendor makes to
a day after it was emitted. The connector never calls a write endpoint. Coverage is always
reported as partial.

Enable: create a connector config of kind `anthropic_claude` with a `credential` that references a
Key Vault secret holding a Console Admin API key (Claude Console organization) or a key with
`read:analytics` (Claude Enterprise; inventory and Claude Code then report `credential_rejected`
or `anthropic_not_found`). For the compliance counts the Compliance API must be enabled and the
key must carry `read:compliance_activities`.

Credential warning: an Admin API key is an organization-wide administrative credential, not an
ordinary API key for model calls. It can also rename API keys and change their status. Give the
connector its own key, keep it only in Key Vault, set an expiration when you create it and rotate
it, as the vendor's documentation advises. The live run needs `NS_LIVE_APPROVED=1` and is handed to
PRP-136 (`live_check.py` only prints the OPEN list).
