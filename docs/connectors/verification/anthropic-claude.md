# Verification: anthropic-claude

Connector kind `anthropic_claude` (PRP-125). Status date: 2026-12-19. The platform.claude.com
pages below were fetched on 2026-12-19 by the PRP-125 orchestrator and implementer
(docs.anthropic.com redirects to platform.claude.com). Nothing on this page comes from memory. A
fact that was not fetched is written `not fetched (OPEN)` and the connector does not depend on it;
a signal the documentation does not have is written `not found`.

Outcome of the design's unverified assumption U-16 ("Anthropic has organization admin, usage/cost
and compliance or audit APIs, and Claude Code usage analytics"): true for Claude Console
organizations, and in part for Claude Enterprise organizations.

| Signal | Decision | Reason |
|---|---|---|
| Organization usage (tokens, requests) | build, daily aggregates by model | Usage and Cost Analytics API (beta), documented fields |
| Cost | build, daily USD by model | Same API, cost endpoint, amount in fractional cents USD |
| Workspace and API key inventory | build, Console organizations only | Admin API list endpoints, documented fields; ids and names only |
| Claude Code usage (Console-authenticated) | build, daily organization-level aggregates | Claude Code Analytics API; records are per actor and are reduced to counts in memory |
| Claude Code usage under subscription sign-ins (Pro, Max, Team, Enterprise) | do not build (OPEN) | Covered only by the Claude Enterprise Analytics API, which was not fetched |
| Compliance or audit records | build daily counts by activity type, opt-in | Compliance API Activity Feed; actor fields are person-level, so no per-event record is emitted |
| Per-event audit records | do not build | Person-level (email, IP address, user agent) |
| Conversation content | never fetched | The Compliance API content endpoints (chats, files, projects, session transcripts) return content and are never called |
| Legacy Usage and Cost API | not used | Documented as legacy; the analytics API replaces it |

## Source URLs and retrieval date

All retrieved 2026-12-19.

| Signal | Source |
|---|---|
| Admin API (availability, credentials, endpoint families, API key fields, cloud platforms, FAQ) | https://platform.claude.com/docs/en/manage-claude/admin-api |
| List API keys (reference) | https://platform.claude.com/docs/en/api/organization/api_keys/list |
| List workspaces (reference) | https://platform.claude.com/docs/en/api/organization/workspaces/list |
| Usage and Cost Analytics API (beta) | https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api |
| Cost endpoint (reference) | https://platform.claude.com/docs/en/api/beta/organization/analytics/cost/list |
| Claude Code Analytics API | https://platform.claude.com/docs/en/manage-claude/claude-code-analytics-api |
| Compliance API | https://platform.claude.com/docs/en/manage-claude/compliance-api |
| Compliance Activity Feed | https://platform.claude.com/docs/en/manage-claude/compliance-activity-feed |

Not fetched (OPEN): the usage endpoint reference page
(https://platform.claude.com/docs/en/api/beta/organization/analytics/usage/list; the guide page
above carries its example response), the Activity Feed API reference with the full activity-type
list, the Claude Enterprise Analytics API (https://platform.claude.com/docs/en/manage-claude/analytics-api),
the Admin API keys page and the Rate Limits API. The pages' own revision dates were not captured.

## Endpoints or reports found

Base URL `https://api.anthropic.com` (host `api.anthropic.com`). Every request carries the
`anthropic-version` header; the documented examples send `2026-10-21`, which the connector sends.

| Signal | Documented endpoint | Build |
|---|---|---|
| Usage | `GET /v1/organizations/analytics/usage` with `anthropic-beta: analytics-usage-cost-2026-08-24`. Query: `starting_at` (RFC 3339, inclusive), `ending_at` (exclusive, required with a bucket width), `time_bucket_width` (`1m`, `1h` or `1d`), `group_by[]` (up to five dimensions), `order_by`, `order`, `limit` (1 to 1,000, default 20), `page` (cursor from `next_page`). Response: `data[]`, `has_more`, `next_page`, `data_refreshed_at` | build: `time_bucket_width=1d`, `group_by[]=model`, `order_by=time`, `order=asc`, `limit=1000` |
| Cost | `GET /v1/organizations/analytics/cost`, same header and query; extra dimensions `cost_type` and `token_type` | build: same query |
| Workspaces | `GET /v1/organizations/workspaces`. Query: `after_id`, `before_id`, `limit` (1 to 1,000), `include_archived` (default false), `include_default` (default false). Response: `data[]`, `has_more`, `first_id`, `last_id` | build: `include_default=true`, `limit=1000`, paged with `after_id` |
| API keys | `GET /v1/organizations/api_keys`. Query: `after_id`, `before_id`, `limit` (1 to 1,000), `status`, `workspace_id`, `created_by_user_id`, `key_types[]` ("Admin API keys are listed only if you ask for them"). Response as above | build: `limit=1000`, paged with `after_id`, no filter |
| Claude Code | `GET /v1/organizations/usage_report/claude_code`. Query: `starting_at` (YYYY-MM-DD, one UTC day), `limit` (default 20, max 1,000), `page` (cursor from `next_page`). Response: `data[]`, `has_more`, `next_page` | build: one request sequence per day |
| Compliance Activity Feed | `GET /v1/compliance/activities`. Filters: `created_at.gte`, `.gt`, `.lte`, `.lt`, `activity_types[]`, `actor_ids[]`, `organization_ids[]`. `limit` default 100, max 5,000. Newest first; next page with `after_id` set to `last_id`. Response: `data[]`, `has_more`, `first_id`, `last_id` | build, opt-in: one request sequence per UTC day (`created_at.gte` and `created_at.lt`), `limit=1000` |
| Compliance content | chats, chat messages, files, projects, sessions and session transcripts under `/v1/compliance/` | never called |
| Writes | Admin API create, update, archive and delete endpoints (workspaces, members, invites, key rename and status) | never called: the connector is read-only and every request is a GET to one of the six paths above |

The usage response example (fields used): `starting_at`, `ending_at`, `group.model`, and in `usage`
`uncached_input_tokens`, `cache_creation`, `cache_read_input_tokens`, `output_tokens`,
`total_tokens`, `server_tool_use`, `requests`. The cost row: `cost.amount`, `cost.currency`,
`cost.list_amount`, `cost.requests`.

## Permissions and admin roles

- Admin API: "available to Claude Console and Claude Enterprise organizations". It "isn't available
  to organizations on the claude.ai Team plan, and an individual Claude Console account can't create
  an Admin API key." In a Console organization "you need the admin organization role to create a
  Console Admin API key". Also accepted: an OAuth token with `org:admin`, or a personal or service
  account key scoped to the organization (with its user's or service account's permissions).
  Claude Enterprise organizations use an Enterprise Admin API key created in claude.ai, and from the
  Admin API page only members, invites and organization info apply to them (so workspace and key
  inventory is Console-only).
- Usage and Cost Analytics API: a Console Admin API key (or another Admin API credential). Claude
  Enterprise organizations use a key with the `read:analytics` scope, created in claude.ai after
  the primary owner turns on the Analytics API. The cost reference says: "Requires an API key with
  the `read:analytics` scope, or an Admin API key."
- Claude Code Analytics API: an Admin API key, an `org:admin` OAuth token, or an
  organization-scoped personal or service account key. "Keys scoped to a single workspace,
  including workspace keys, don't work."
- Compliance Activity Feed: any key with `read:compliance_activities`: a Compliance Access Key
  created in claude.ai, or an Admin API key. "Admin API keys can read only the Activity Feed." The
  Compliance API must be enabled for the organization first.

Credential used here: one key stored in Key Vault and referenced by the config's `credential`
(kind `key_vault_secret`), sent in the `x-api-key` header to `api.anthropic.com` only. The
connector never reads, logs or stores it. OAuth bearer tokens and Workload Identity Federation are
documented alternatives the connector does not build (OPEN).

The manifest declares a placeholder Key Vault reference,
`https://ns-connectors.vault.azure.net/secrets/anthropic-admin-reader`; the real reference is the
stored config's `credential`.

Credential warning carried into the runbook (README): an Admin API key is an organization-wide
administrative credential, distinct from the ordinary API keys used for model calls. The analytics
page says: "If you call these endpoints with an Admin API key, give the service that collects this
data its own key. Store the key in a secrets manager and rotate it regularly. For a Console Admin
API key, setting a key expiration when you create the key enforces the rotation." The Admin API
can also rename keys and change their status; the connector never calls those endpoints, but the
key permits them, which is why it lives only in Key Vault.

## Licence or plan required

- A Claude Console organization (with an admin) or a Claude Enterprise organization. Not the
  claude.ai Team plan, not an individual Console account.
- Cost endpoint: "not available to organizations with HIPAA readiness enabled: their API requests
  return a 400 error." The usage endpoint reference was not fetched (OPEN).
- Compliance API: Claude Enterprise and Claude Console customers, after the Compliance API is
  enabled; "Recording begins when the Compliance API is first enabled ... Earlier activity is not
  backfilled."
- Claude Code Analytics: covers only usage authenticated against a Claude Console organization;
  "not available" on Claude Platform on AWS.

## Fields used

Anything not listed here is not read; pydantic drops every other key at parse time.

Usage rows: `starting_at`, `ending_at`, `group.model`, `usage.total_tokens`, `usage.requests`
(`uncached_input_tokens`, `cache_read_input_tokens` and `output_tokens` are modelled, not emitted).
Cost rows: `starting_at`, `ending_at`, `group.model`, `cost.amount`, `cost.currency`. Envelope:
`data`, `has_more`, `next_page`, `data_refreshed_at`. Mapping: `tokens` (unit tokens) and
`interactions` (requests) per model and for the day; `cost` (unit currency, USD, the fractional
cents divided by 100) per model and for the day. A row with no model is `unattributed`; a model
name that is not a lowercase token is `other`.

Workspaces: `id`, `name`, `created_at`, `archived_at`, `data_residency.workspace_geo`. API keys:
`id`, `name`, `created_at`, `created_by.type`, `created_by.id`, `expires_at`, `key_type`,
`principal.type`, `principal.user_id`, `principal.service_account_id`, `scope.type`,
`scope.workspace_id`, `status`. Not read: `partial_key_hint`, workspace `tags`, `compartment_id`,
`external_key_id`, `display_color`, `user_profile_id`. A user id (creator or principal) is
pseudonymized; a service account id is kept. Last-used time: not found (no such field is
documented), so it is not sent.

Claude Code records: `date`, `actor.type`, `actor.email_address` or `actor.api_key_name` (both only
passed through the pseudonymizer in memory to count distinct actors, never kept),
`customer_type`, `core_metrics.num_sessions`, `core_metrics.lines_of_code.added` and `.removed`,
`commits_by_claude_code`, `pull_requests_by_claude_code`, `tool_actions.{edit_tool,
multi_edit_tool, write_tool, notebook_edit_tool}.{accepted, rejected}`, `model_breakdown[].model`,
`.tokens.{input, output, cache_read, cache_creation}`, `.estimated_cost.{currency, amount}`
(amount documented as cents USD). Not read: `organization_id`, `terminal_type`,
`subscription_type`, `is_remote`. Mapping: `active_users`, `interactions` (`sessions`, `commits`,
`pull-requests`), `lines_accepted` (`lines-added`, `lines-removed`), `suggestions_accepted` and
`suggestions_shown` (accepted plus rejected) per tool, `tokens` and `cost` per model and for the
day. Source system `claude_code`.

Activity Feed: `id` (de-duplication within the day only), `created_at`, `type`, `actor.type`,
`actor.user_id` (pseudonymized in memory to count distinct users, never kept). Not read:
`actor.email_address`, `actor.ip_address`, `actor.user_agent`, `organization_id`,
`organization_uuid` and every type-specific field. Mapping: `interactions` with feature
`activity` (the day total) and `activity.<type>` per type (`activity.other` when the type is not a
short lowercase token), `active_users` with feature `activity`.

## Latency and granularity

- Usage and cost: "Data typically refreshes within 4 hours of the underlying usage and can take up
  to 24 hours. Values can change later". The cost reference adds that values "can be revised ...
  until about 7 days after the end of the calendar month". A day is emitted only when it ends at or
  before `data_refreshed_at`; a day already emitted is not re-read after a later revision (known
  limit, OPEN). `starting_at` must be on or after 2026-01-01 and within the last 365 days; one
  request spans at most 31 days. Granularity used: one UTC day, by model; workspace-level split is
  not emitted (a workspace id is mixed case and is not a feature token).
- Claude Code: daily per actor; "available with up to a 1-hour delay"; retention "no specified
  deletion period"; calls are free. A day is read once it ended more than an hour ago.
- Activity Feed: "queryable within 1 minute of occurring" (some `ccr_session_deleted` activities
  take hours or days and are missed once their day was read: known limit); retention 6 years.
- Inventory: current state; no latency stated (OPEN).

## Rate limits

- Compliance API: all `/v1/compliance/*` endpoints share 600 requests per minute per parent
  organization.
- Usage and Cost Analytics: an "organization-level rate limit" is referenced on the Analytics APIs
  page, which was not fetched (OPEN).
- Admin API and Claude Code Analytics: no limit stated on the pages fetched (OPEN).
- Behaviour: a 429 maps to `rate_limited`, stops the run and keeps the previous watermark;
  `Retry-After` is honoured when numeric. The connector spends at most 200 requests per run and
  reads at most 7 days per run.

## Cloud availability

- Claude API (`api.anthropic.com`): documented for every signal. Supported cloud: Commercial only.
  No Azure Government availability is stated, so a Government configuration is refused with
  `connector_cloud_unsupported` before any request, and nothing is rerouted.
- Claude Platform on AWS and Claude Models on Google Cloud (Anthropic managed) use their own base
  URL and credentials; the Claude Code Analytics API is not available on Claude Platform on AWS.
  Not built (OPEN).
- Claude models served through Azure AI Foundry or the customer's gateway are out of scope here
  (seen through the telemetry path).

## Content fields present and dropped

- Usage and cost: no content. The `actor` dimension (user email address and name) is never
  requested.
- API keys: `partial_key_hint` ("Partially redacted hint for the API key") is never modelled. A key
  name shaped like a key, an email or a URL is replaced by the key id. No endpoint used returns a
  key value.
- Claude Code: `actor.email_address` and `actor.api_key_name` are person-level or key-level and
  are dropped after pseudonymization; `terminal_type` is dropped. No prompt, file path or code is
  documented in the payload; any such key is dropped at parse time.
- Activity Feed: actor `email_address`, `ip_address`, `user_agent` dropped; type-specific fields
  (chat, file, project ids, `filename`, `title`) dropped. The feed documents that `filename` and
  `title` are now always null or empty; they are dropped anyway.
- Content endpoints (chats, files, projects, session transcripts) return prompt and response
  content and are never called. The content item of PRP-125 (a `ContentEnvelope` through PRP-103's
  capture policy) did not run.
- An output guard re-checks every report and inventory attribute map for unknown keys and email-,
  URL- or key-shaped strings.

## Degradation if absent

| Condition | Reason code | Coverage |
|---|---|---|
| 401 or 403 (wrong key type, not an admin, Team plan, workspace-scoped key) | `credential_rejected` | that signal not answered |
| 404 | `anthropic_not_found` | that signal not answered |
| 400 (for example HIPAA readiness on the cost endpoint) | `anthropic_request_refused` | not answered |
| 410 (cursor expired after a data refresh) | `anthropic_cursor_expired` | not answered; the read restarts next run |
| `data_refreshed_at` null | `analytics_not_refreshed` | not answered; no row, never zero |
| A page cap or an unreadable row, record or activity | `analytics_truncated`, `analytics_unreadable`, `claude_code_truncated`, `claude_code_unreadable`, `compliance_feed_truncated`, `compliance_feed_unreadable`, `inventory_truncated`, `inventory_unreadable` | nothing emitted for that read |
| A day with no rows, records or activities | none | no report for that day: unknown, never zero |
| 429 | `rate_limited` | run stops, watermark kept |
| Claude Enterprise subscription Claude Code use, per-event audit, content | not built | coverage always partial: seven expected signals, at most five answered |

The connector never substitutes an inferred or estimated number for a missing one.

## Fixtures recorded

none recorded from a live call. The test fixtures in
`connectors/reference/anthropic-claude/tests/anthropic_tests/ac_fakes.py` are synthetic, shaped
like the example responses on the pages above with every id, name, email and amount replaced, and
marked synthetic. Key-shaped strings are assembled at run time.
