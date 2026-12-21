# Verification: github-issues

Write connector for the `ticket_create` action kind (PRP-133). Every fact below was read on
2026-12-20 from the GitHub documentation page cited next to it. Nothing here comes from memory,
blogs or community posts. A fact the pages did not state is written "not found" and nothing in
the connector depends on it.

## Verdict

Built for GitHub.com and GHE.com (data residency) in Commercial deployments. Government
deployments do not register the connector: GitHub is outside the Azure Government boundary and
NeuroSphere never sends Government incident data to a Commercial service. GitHub Enterprise
Server is accepted only when the operator names its host and sets the server flag; the GHES pages
were read for version 3.23.

The connector creates an issue, reads it back by the number the create call returned, and undoes
a create by closing the issue with a comment (state `closed`, `state_reason` `not_planned`). It
never deletes an issue: the REST issues page documents no delete endpoint, and deletion in the
web UI is admin-only (owner decision GD-29: undo closes, a ticket is never deleted).

## Source URLs and retrieval date

| Ref | URL | Retrieved |
|---|---|---|
| G1 | https://docs.github.com/en/rest/issues/issues | 2026-12-20 |
| G2 | https://docs.github.com/en/rest/issues/comments | 2026-12-20 |
| G3 | https://docs.github.com/en/rest/search/search | 2026-12-20 |
| G4 | https://docs.github.com/en/search-github/searching-on-github/searching-issues-and-pull-requests | 2026-12-20 |
| G5 | https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens | 2026-12-20 |
| G6 | https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps (first 100,000 of 108,207 characters read) | 2026-12-20 |
| G7 | https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api | 2026-12-20 |
| G8 | https://docs.github.com/en/rest/about-the-rest-api/api-versions | 2026-12-20 |
| G9 | https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens | 2026-12-20 |
| G10 | https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps | 2026-12-20 |
| G11 | https://docs.github.com/en/enterprise-cloud@latest/rest/using-the-rest-api/getting-started-with-the-rest-api | 2026-12-20 |
| G12 | https://docs.github.com/en/enterprise-server@latest/rest/using-the-rest-api/getting-started-with-the-rest-api (links point at enterprise-server@3.23) | 2026-12-20 |
| G13 | https://docs.github.com/en/issues/tracking-your-work-with-issues/administering-issues/deleting-an-issue | 2026-12-20 |

## Endpoints or reports found

| Operation | Endpoint | Status | Source | Coded |
|---|---|---|---|---|
| Create issue | `POST /repos/{owner}/{repo}/issues`; `title` required; `body` and `labels` optional | Confirmed: 201, 400, 403, 404, 410 (issues disabled), 422, 503 | G1 | yes (apply) |
| Get issue | `GET /repos/{owner}/{repo}/issues/{issue_number}` | Confirmed: 200, 301 (transferred), 304, 404, 410 (deleted) | G1 | yes (verify) |
| Update issue | `PATCH /repos/{owner}/{repo}/issues/{issue_number}`; `state` `open` or `closed`; `state_reason` `completed`, `not_planned`, `duplicate`, `reopened`, `null`, ignored unless `state` changes | Confirmed: 200, 301, 403, 404, 410, 422, 503 | G1 | yes (rollback closes) |
| Comment on issue | `POST /repos/{owner}/{repo}/issues/{issue_number}/comments`; `body` required | Confirmed: 201, 403, 404, 410, 422 | G2 | yes (rollback comment) |
| Search issues | `GET /search/issues` with `q`; qualifiers `repo:OWNER/NAME`, `is:issue`, `in:body`; quotes around multi-word terms; not case sensitive; at most 1,000 results; query at most 256 characters excluding qualifiers | Confirmed | G3, G4 | yes, best effort only (see Degradation) |
| Delete issue | No REST endpoint on G1. Web UI only, repository admins, after the organization owner enables it | Confirmed absent | G1, G13 | no (never deletes) |

Headers on every call: `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`
(supported until March 10, 2028; `2026-03-10` is also supported with no end date; an omitted
header defaults to `2022-11-28`, G8), `Authorization: Bearer <token>` (G1) and a `User-Agent`
(required; a missing one is rejected and an invalid one returns 403, G11). The connector pins
`2022-11-28`, the version the field lists above were read against.

Base URLs: `https://api.github.com` for GitHub.com; `https://api.SUBDOMAIN.ghe.com` for GHE.com
data residency (G11); `https://HOSTNAME/api/v3` for GitHub Enterprise Server (G12).

Issue body maximum size: not found on G1, G2 or by a docs.github.com search. The ticket template
is short and fixed (ids and links only, at most 25 affected entities and 25 links before an
"and N more" line), so no limit is relied on.

Whether search matches text inside an HTML comment, how punctuation is tokenised, and how soon a
new issue is searchable: not found on G3 or G4. The idempotency marker is therefore a visible
line in the body (`NeuroSphere ticket marker: nsticket<hex>`), searched with `in:body`, and
search is only a second guard (see Degradation).

## Permissions and admin roles

| Credential | What the pages say | Source |
|---|---|---|
| Fine-grained personal access token | Issues `write` for create, update and comment; Issues `read` for get. Update and comment are flagged as needing "additional permissions" that G5 does not name (not found) | G5 |
| GitHub App (installation or user token) | Same Issues levels | G6 |
| Classic personal access token | `repo` grants full access to every public and private repository the user can reach; no narrower issue scope exists | G9, G10 |
| Search permission | `GET /search/issues` is not listed on G5 and was not in the part of G6 that was read: not found | G5, G6 |

Recommendation (from G9): GitHub recommends fine-grained tokens over classic ones, and a GitHub
App "to access resources on behalf of an organization, or for long-lived integrations". The
operator should install a GitHub App (or, for a trial, a fine-grained token) limited to the one
ticket repository with Issues read and write and nothing else. A classic token is not
recommended: it reaches every repository of the user. An organization that requires approval of
fine-grained tokens leaves a new token pending (public resources only) until approved (G9).

Who may act: "Any user with pull access to a repository can create an issue" (G1); `labels` need
push access and are "silently dropped" without it (G1); editing (closing) needs the issue owner,
push access or the Triage role (G1).

## Licence or plan required

Any GitHub plan with Issues enabled on the repository. A repository with issues disabled returns
410 on create (G1). GHE.com and GitHub Enterprise Server need the matching GitHub Enterprise
plan (G11, G12). No other plan requirement was found.

## Fields used

Request fields: `title`, `body`, `labels` (create); `state`, `state_reason` (update);
`body` (comment). The connector sends an empty `labels` list: labels need push access and are
silently dropped without it (G1), so a label would make verify depend on the credential's role.
The severity is in the title instead.

Response fields read: `number`, `html_url`, `state`, `title`, `body`, `labels[].name` (G1),
and from search `items[].number`. `id`, `node_id`, `user`, `assignees` and the rest are not read.

## Latency and granularity

Create and get are synchronous REST calls. Search indexing delay: not found (G3, G4), which is
why verify never relies on search. Granularity: one issue per approved intent.

## Rate limits

| Limit | Value | Source |
|---|---|---|
| Primary, personal access token | 5,000 requests per hour | G7 |
| Primary, GitHub App installation | 5,000 per hour base, +50 per repository beyond 20 and +50 per organization user beyond 20, at most 12,500; 15,000 for GitHub Enterprise Cloud organizations | G7 |
| Search | 30 requests per minute authenticated (10 unauthenticated) | G3 |
| Secondary | 100 concurrent requests; 900 points per minute (GET 1, POST/PATCH 5); content creation "generally" about 80 per minute and 500 per hour | G7 |
| Exceeded | 403 or 429; `retry-after` or `x-ratelimit-reset`; else wait at least a minute, then back off exponentially | G7 |

The connector makes at most one search, one create and one get per apply, and never retries a
create itself. A 403 or 429 carrying `retry-after` or `x-ratelimit-remaining: 0` is reported as
`github_rate_limited` (retryable); the executor's own retry rules apply.

## Cloud availability

| Deployment | GitHub.com / GHE.com | GitHub Enterprise Server |
|---|---|---|
| Commercial | registered when configured | registered when the host is configured and `NS_TICKETS_GITHUB_ENTERPRISE_SERVER=true` |
| Government | not registered (`ticket_host_outside_cloud`) | not registered: whether a GHES host sits inside the Government boundary is not something NeuroSphere can verify (OPEN) |

The host is the configured one only. It is never taken from a request or an intent, and a
configuration whose host is outside the deployment's cloud is refused at registration, never
rerouted.

## Content fields present and dropped

The issue body is a fixed template over ids, a severity, a status, the alert rule id and name,
link kinds and refs, affected entity canonical ids, a NeuroSphere deep link and the idempotency
marker. No captured prompt or response, no timeline comment and no person identifier other than
the pseudonymous owner id is ever written. The `body` field GitHub returns is compared by digest
during verify and is not stored, logged or audited.

## Degradation if absent

| Situation | Reason code | Effect |
|---|---|---|
| `NS_TICKETS_GITHUB_ENABLED` unset | `tickets_github_disabled` | not registered; `ticket_create` stays advisory |
| Repository or credential reference missing or malformed | `tickets_github_repository_unconfigured`, `tickets_github_credential_unconfigured` | not registered |
| Host not allowed for the cloud | `ticket_host_outside_cloud`, `ticket_host_invalid` | not registered |
| 401 from GitHub | `credential_rejected` | apply fails; no response text kept |
| 403 or 429 rate limited | `github_rate_limited` | retryable failure |
| 404 or 410 on create | `ticket_repository_unavailable` | apply fails |
| Lost create response | none | apply is never repeated by the executor; verify falls back to an `in:body` marker search; not found means `apply_not_observed` for the operator, never a second issue |

## Fixtures recorded

None from a live system. The tests use synthetic responses built from the field lists on G1 and
G3 (repository `example-org/ns-tickets`), served through `httpx.MockTransport`. The live run
(create one issue in a private test repository, read it back, close it) is OPEN and handed to
PRP-136.
