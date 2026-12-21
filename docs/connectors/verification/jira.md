# Verification: jira

Ticket target for the `ticket_create` action kind (PRP-133). Every fact below was read on
2026-12-20 from the Atlassian developer page cited next to it. Community posts were not used.

## Verdict

Not built. Jira Cloud REST API v3 documents create, read, transition, comment and search. It also
documents a delete endpoint covered by the same classic write scope, so a future connector must
refuse deletes in code. Two facts a build needs are not documented on the pages read: a
non-interactive credential narrower than a user's API token (OAuth 2.0 3LO supports the
authorization code flow only), and data residency or Government availability. NeuroSphere
registers Jira in the ticket system registry as `not_built` with the reason "no service
credential option and no residency facts verified (docs/connectors/verification/jira.md)". A
`ticket_create` aimed at Jira is refused as advisory with that reason, and nothing is stubbed to
succeed. A real connector also needs its own package, lockfile and image changes (PRP-133
clarification 9).

## Source URLs and retrieval date

| Ref | URL | Retrieved |
|---|---|---|
| J1 | https://developer.atlassian.com/cloud/jira/platform/swagger-v3.v3.json (the OpenAPI document behind the v3 reference, parsed locally) | 2026-12-20 |
| J2 | https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/ | 2026-12-20 |
| J3 | https://developer.atlassian.com/cloud/jira/platform/rate-limiting/ | 2026-12-20 |
| J4 | https://developer.atlassian.com/cloud/jira/platform/oauth-2-3lo-apps/ | 2026-12-20 |

The HTML page https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/ was
truncated when fetched on 2026-12-20; J1 was used instead.

## Endpoints or reports found

| Operation | Endpoint | Status | Source |
|---|---|---|---|
| Create issue | `POST /rest/api/3/issue`; `description` takes Atlassian Document Format; 201 returns `id`, `key`, `self`; 400, 401, 403, 422 | Confirmed | J1 |
| Get issue | `GET /rest/api/3/issue/{issueIdOrKey}`; 200, 401, 404 | Confirmed | J1 |
| Transitions | `GET` and `POST /rest/api/3/issue/{issueIdOrKey}/transitions` (`transition.id`); 204 on success | Confirmed | J1 |
| Add comment | `POST /rest/api/3/issue/{issueIdOrKey}/comment`; 201 | Confirmed | J1 |
| Delete issue | `DELETE /rest/api/3/issue/{issueIdOrKey}` exists; needs Delete issues; classic scope `write:jira-work` also covers it | Confirmed (would be refused in code) | J1 |
| Old search | `GET`/`POST /rest/api/3/search`: deprecated, "Currently being removed" (CHANGE-2046) | Confirmed | J1 |
| Current search | `GET`/`POST /rest/api/3/search/jql`; bounded JQL; `nextPageToken`; "Recent updates might not be immediately visible in the returned search results." | Confirmed | J1 |

## Permissions and admin roles

Create needs the Browse projects and Create issues project permissions, scope `write:jira-work`
(granular `write:issue:jira`, beta). Get and search need Browse projects, scope `read:jira-work`.
Transition needs Transition issues; comment needs Add comments (J1).

Authentication: basic auth with an account email and API token, which J2 describes as suited to
"simple scripts and manual calls" (apps should use OAuth 2.0); OAuth 2.0 (3LO) "currently
supports the code grant flow only" (J4). A service-account or client-credentials option: not
found on J2 or J4.

## Licence or plan required

Jira Cloud. Burst limits differ between paid and Free plans (J3). No other plan requirement was
found.

## Fields used

None (not built).

## Latency and granularity

Create and get are synchronous. Search may lag recent updates (J1). Granularity would be one issue
per approved intent.

## Rate limits

From March 2, 2026, points-based hourly quotas apply to Forge, Connect and OAuth 2.0 apps; "API
token traffic is not affected" and stays under burst limits (paid: GET 100/s, POST 100/s, PUT
50/s, DELETE 50/s; Free: 25/25/12/12). Per-issue writes: 20 per 2 seconds and 100 per 30 seconds.
Limited requests get HTTP 429 with `Retry-After`. Testing rate limits against Atlassian cloud
tenants is prohibited (J3).

## Cloud availability

Not researched on official pages: not found. Jira is not registered in any NeuroSphere
deployment.

## Content fields present and dropped

Not built; nothing is sent.

## Degradation if absent

Registry status `not_built`, reason as in the Verdict. A `ticket_create` aimed at Jira is refused
with `ticket_system_not_built`.

## Fixtures recorded

None.

## Open items

- A credential narrower than a user API token (scoped tokens, service accounts, client
  credentials): not found on J2 or J4.
- Description (ADF) size limit: not stated.
- `/rest/api/3/...` through `api.atlassian.com/ex/jira/{cloudid}`: J4 shows only a `/rest/api/2/`
  example.
- Removal date of the old `/rest/api/3/search` (changelog CHANGE-2046 not fetched).
- Data residency and Government availability: not researched.
