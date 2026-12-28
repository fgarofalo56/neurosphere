# Verification: github-copilot

Connector kind `github_copilot` (PRP-123). Status date: 2026-12-19. The docs.github.com pages
below were fetched on 2026-12-19 by the PRP-123 orchestrator and implementer. Nothing on this page
comes from memory. A fact that was not fetched is written `not fetched (OPEN)` and the connector
does not depend on it; a signal the documentation does not have is written `not found`.

Outcome of the design's unverified assumption U-13 ("GitHub Copilot has organization or enterprise
APIs for seats and usage metrics, and Copilot events in the audit log"):

| Signal | Decision | Reason |
|---|---|---|
| Seats | build, as counts only | Documented REST endpoint (public preview), scope `read:org` |
| Usage metrics | build, organization-level aggregates only | Documented report API, response is `download_links` to report files; aggregate field names are documented |
| Audit events | do not build (OPEN) | `copilot.*` events cover seat and policy administration only, never interactions. The enterprise endpoint is documented as classic-PAT only, and the `@timestamp` unit, the `copilot` phrase filter and the organization plan are not verified |
| Per-user usage reports | do not build | Person-level (`user_login`); the PRP allows aggregates only |
| Older `/orgs/{org}/copilot/metrics` endpoint | not used | Superseded by the report API on the same page set; its fate is not stated |
| Prompt, chat and code content | never fetched | No documented endpoint returns it and the connector requests none |

## Source URLs and retrieval date

All retrieved 2026-12-19.

| Signal | Source |
|---|---|
| Seats (endpoint, scopes, fields, pagination) | https://docs.github.com/en/rest/copilot/copilot-user-management |
| Usage metrics report API (endpoints, response schema, callers, history) | https://docs.github.com/en/rest/copilot/copilot-metrics |
| Usage metrics reference (NDJSON exports) | https://docs.github.com/en/copilot/reference/copilot-usage-metrics/copilot-usage-metrics |
| Usage metrics field names | https://docs.github.com/en/copilot/reference/copilot-usage-metrics/metrics-api-fields |
| Copilot audit log events | https://docs.github.com/en/enterprise-cloud@latest/admin/monitoring-activity-in-your-enterprise/reviewing-audit-logs-for-your-enterprise/audit-log-events-for-your-enterprise |
| Enterprise audit log API | https://docs.github.com/en/enterprise-cloud@latest/admin/monitoring-activity-in-your-enterprise/reviewing-audit-logs-for-your-enterprise/using-the-audit-log-api-for-your-enterprise , https://docs.github.com/en/enterprise-cloud@latest/rest/enterprise-admin/audit-log |
| Organization audit log API | https://docs.github.com/en/enterprise-cloud@latest/rest/orgs/orgs |

The pages' own revision dates were not captured; the retrieval date is the only date recorded
(OPEN: page revision dates). The seats page says: "These endpoints are in public preview and
subject to change."

## Endpoints or reports found

| Signal | Documented endpoint | Build |
|---|---|---|
| Seats | `GET https://api.github.com/orgs/{org}/copilot/billing/seats`, query `page` (default 1) and `per_page` (default 50, max 100). Response: `total_seats` and `seats`. Also documented, not used: `GET /orgs/{org}/copilot/billing` and `GET /orgs/{org}/members/{username}/copilot` | build |
| Seats, write | POST and DELETE `selected_teams` and `selected_users` (need `admin:org`) | never called: the connector is read-only |
| Usage metrics, 28-day | `GET https://api.github.com/orgs/{org}/copilot/metrics/reports/organization-28-day/latest`. Response: `download_links` (array of URIs), `report_start_day`, `report_end_day`. The 28-day aggregate files wrap daily records in a `day_totals` array | build |
| Usage metrics, 1-day | `GET /orgs/{org}/copilot/metrics/reports/organization-1-day?day=YYYY-MM-DD`. Response: `download_links`, `report_day`. Some 1-day endpoints return 204 with no content | not used (the 28-day report carries daily records); OPEN |
| Usage metrics, enterprise | the same reports under `/enterprises/{enterprise}/copilot/metrics/reports/...` | not built (OPEN) |
| Usage metrics, per user | `repos-1-day`, `user-teams-1-day`, `users-1-day`, `users-28-day/latest` | not used: person-level |
| Report files | the `download_links` URIs, "signed URLs with a limited expiration time" | build: fetched without the bearer token, https only, see "Cloud availability" |
| Audit | `GET https://api.github.com/enterprises/{enterprise}/audit-log` (documented: page, per_page max 100, `after`/`before` cursors from the Link header, `order`, `phrase`, `include`) and `GET /orgs/{org}/audit-log` | do not build (OPEN) |

The audit `copilot.*` actions documented are seat and policy administration (for example
`copilot.cfb_seat_added`, `copilot.cfb_seat_cancelled`, `copilot.plan_changed`,
`copilot.content_exclusion_changed`); none describes an interaction or carries content.

## Permissions and admin roles

| Signal | Permission (documented) |
|---|---|
| Seats | Classic or OAuth scope `manage_billing:copilot` or `read:org`; the connector asks for `read:org` (least privilege for reads). "Only organization owners can view assigned seats." The fine-grained token permission for seats is not stated (OPEN) |
| Usage metrics, organization | Organization owners, or the fine-grained permission "View Organization Copilot Metrics"; classic tokens need `read:org` |
| Usage metrics, enterprise | Enterprise owners, billing managers or "View Enterprise Copilot Metrics"; classic tokens need `manage_billing:copilot` or `read:enterprise` |
| Audit (not built) | Scope `read:audit_log`; the enterprise page says the endpoints "only support authentication using a personal access token (classic)" |

The manifest declares a placeholder Key Vault reference,
`https://ns-connectors.vault.azure.net/secrets/github-copilot-reader`; the real reference is the
stored config's `credential`.

Token type used here: a token stored in Key Vault and referenced by `credential` (kind
`key_vault_secret`), with scope `read:org`. The connector never reads or logs it. A fine-grained
token or a GitHub App installation token that carries the same permissions is not verified for
seats (OPEN).

## Licence or plan required

- Seats: the endpoint "lists all Copilot seats for which an organization with a Copilot Business
  or Copilot Enterprise subscription is currently being billed." No policy requirement is stated.
- Usage metrics: the "Copilot usage metrics" policy must be "Enabled everywhere". The plan is not
  stated beyond that (OPEN).
- Audit: the organization plan is not stated on the REST page; the enterprise documentation set
  is GitHub Enterprise Cloud (OPEN, not built).

## Fields used

Anything not listed here is not read; pydantic drops every other key at parse time.

Seats (`seats[]`): `assignee.id` (an opaque numeric id, pseudonymized before use and never
stored), `plan_type` (business, enterprise, unknown or access), `pending_cancellation_date`,
`last_activity_at`. Top level: `total_seats`. Not read: `assignee.login`, `assignee.name`,
`assignee.email`, `assigning_team`, `last_activity_editor`, `last_authenticated_at`,
`created_at`.

Usage metrics (one aggregate record per day): `day`, `daily_active_users`, `weekly_active_users`,
`monthly_active_users`, `user_initiated_interaction_count`, `code_generation_activity_count`,
`code_acceptance_activity_count`. Wrapper: `day_totals`. Not read: lines-of-code sums, every
`totals_by_*` breakdown, `pull_requests`, per-user fields (`user_id`, `user_login`, `used_*`).

Mapping to `usage-report` metrics: seats to `seats_assigned` and `seats_active`; active users to
`active_users` with a feature token (`daily`, `weekly`, `monthly`); interaction counts to
`interactions` (features null, `code-generation`, `code-acceptance`). Granularity: seats are a
point-in-time `period_total`; metrics are `day`.

OPEN: the report file format. The reference page says per-user exports are NDJSON and that the
28-day aggregate reports wrap daily records in `day_totals`; the format of the aggregate files is
not otherwise stated. The parser accepts one JSON document or NDJSON lines and reads only the
fields above; a file it cannot read is a reason code, never a zero.

## Latency and granularity

- Seats: current state, no latency stated (OPEN). `last_activity_at` only reflects IDE activity for
  users who "must have telemetry enabled in their IDE for Copilot in the IDE activity to be
  reflected in last_activity_at", so the active-seat count is a lower bound.
- Usage metrics: 1-day reports are available "starting from October 10, 2025"; history goes back
  "up to 1 year". Report latency, a minimum active-user threshold and a deprecation notice are not
  stated (OPEN). A 204 means "no report", never zero usage.

## Rate limits

- Seats and usage: no limit is stated on the REST pages fetched; a 429 maps to `rate_limited` and
  stops the run, `Retry-After` is honoured when present. Primary rate-limit headers were not
  fetched (OPEN).
- Audit (not built): 1,750 queries per hour per user and IP address; 403 or 429 means wait.

## Cloud availability

- github.com (`api.github.com`): documented. The connector lists Commercial only: GitHub is not
  an Azure Government service and no Government route is verified, so a Government configuration
  is refused with `connector_cloud_unsupported` and nothing is rerouted.
- GitHub Enterprise Server, GHE.com (data residency): availability of these endpoints is not
  stated (OPEN). They are refused: the only host called is `api.github.com`.
- Report download host: the pages state only that the links are signed URLs. The exact host is
  not stated (OPEN). The connector fetches a link only when it is https, has no port and no
  credentials in the URL, and its host is `githubusercontent.com` or a subdomain of it (declared
  as an allowed host); any other host is refused with `download_link_host_rejected`. The
  `githubusercontent.com` family is an assumption to confirm in the live run (PRP-136).
- Redirects: the package checks only the links it builds or is given. The control for a redirect
  is the runner's HTTP client, which follows none and refuses a `Location` off the descriptor's
  allowed hosts (`connector_runner/egress.py`, proven in `test_connector_egress.py`).

## Content fields present and dropped

- Seats: `assignee.login`, `assignee.name` and `assignee.email` are person-level and are dropped
  at parse time; only an id that is pseudonymized in memory is used, to count distinct seats.
  `assigning_team`, `last_activity_editor` are dropped.
- Usage metrics: the aggregate record has no content. Per-language, per-model, per-IDE and
  pull-request breakdowns are not modelled and so dropped.
- No endpoint used returns prompts, chat text, suggestions or code. An output guard
  re-checks every dumped report for unknown keys and email-, path- or url-shaped strings.

## Degradation if absent

| Condition | Reason code | Coverage |
|---|---|---|
| 401 or 403 (wrong or missing scope, not an owner) | `credential_rejected` | that signal not answered |
| 404 | `github_not_found` | that signal not answered |
| 204 from the report API | `usage_report_unavailable` | not answered; no row emitted |
| Report file unreadable or from an unlisted host | `usage_report_unreadable`, `download_link_host_rejected` | not answered |
| Seats listing cut short (page cap reached or fewer seats than `total_seats`) | `seats_truncated` | no seats row is emitted, never a partial count |
| 429 | `rate_limited` | run stops |
| Audit events | not built | coverage always partial: expected 3 signals, at most 2 answered |

The connector never substitutes an inferred or estimated number for a missing one.

## Fixtures recorded

none recorded from a live call. The test fixtures under `connectors/reference/github-copilot/tests/`
are synthetic, built from the documented field names (the pages above carry no example response
body), and are marked synthetic.
