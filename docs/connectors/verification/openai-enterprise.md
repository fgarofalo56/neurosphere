# Verification: openai-enterprise

Connector kind `openai_enterprise` (PRP-124). Status date: 2026-12-19. Outcome of the design's
unverified assumption U-15 ("ChatGPT Enterprise has a compliance API and admin/usage APIs available
to workspace owners"): **partly verified, nothing buildable.** A Compliance API exists for
ChatGPT Enterprise and Edu workspaces, but its endpoint paths, field names and event types are not
published on any page that could be fetched, and no ChatGPT Enterprise usage, analytics or custom
GPT inventory API was found. **The descriptor stays `not_built`** with the reason "Compliance API
documented but its endpoint paths are unverified; no ChatGPT Enterprise usage API found;
recorded 2026-12-19". Nothing on this page comes from memory, from third-party sites or from
redirected content.

## Source URLs and retrieval date

All retrieved 2026-12-19.

| URL | Result |
|---|---|
| https://help.openai.com/en/articles/9261474-compliance-api-for-chatgpt-enterprise-edu-and-chatgpt-for-teachers | Read. Describes the Compliance Platform: availability, key type, permissions, retention. States no endpoint path, base URL, event type or rate limit. |
| https://chatgpt.com/admin/api-reference | 308 redirect to https://admin.openai.com/admin/api-reference |
| https://admin.openai.com/admin/api-reference | HTTP 403 for an unauthenticated fetch. The endpoint reference could not be read. |
| https://developers.openai.com/api/reference/resources/organization/subresources/audit_logs/subresources/usage | Read. The organization Usage and Costs API of the OpenAI API platform (not ChatGPT Enterprise). |

## Endpoints or reports found

Per signal:

| Signal | Documented endpoint or export | Decision |
|---|---|---|
| Workspace users | not found. The Compliance Platform page names no user listing. | Not built. |
| ChatGPT Enterprise usage | not found. No usage, analytics or adoption API or export for a ChatGPT Enterprise workspace is stated on any page read. | Not built. Recorded OPEN. |
| Custom GPT inventory | not found. No listing of custom GPTs is stated. | Not built. Recorded OPEN. |
| Compliance records: audit logs, authentication logs, app logs | The Compliance Logs Platform is documented as the source for "logs and metadata from your ChatGPT workspace", but the page gives no base URL or path and links to the Admin API reference, which returned 403. Paths: **unverified**. | Not built. Recorded OPEN. |
| Compliance records: conversation messages | Same platform; a separate permission, "Conversation messages". These records are content. | Never requested, never ingested. |
| OpenAI API platform usage and costs (`GET /v1/organization/usage/*`, `GET /v1/organization/costs`, admin key) | Documented, but they report API platform usage by project, model and key, not ChatGPT Enterprise workspace use. | Out of scope per PRP-124 clarification 5. Not presented as ChatGPT Enterprise usage. |

The older stateful route of the Compliance API was removed on 2026-06-05 per the same page, so any
integration must use the current logs source; that source's paths are the unverified part.

## Permissions and admin roles

Documented (Help Center page): a workspace-scoped Admin key "with the permissions required for your
integration", created by a workspace owner or admin. A workspace owner or admin can grant access to
individual log categories (audit, authentication, app logs). Only a workspace owner can grant broad
compliance access or the "Conversation messages" permission. If this connector is ever built it
asks for the log categories it needs and never for "Conversation messages". Exact permission names:
unknown.

## Licence or plan required

Documented: "The Compliance Platform is available to ChatGPT Enterprise and Edu workspaces." Other
plans: not stated, treated as unavailable. The plan for any usage export: not found.

## Fields used

None. No field is read because no endpoint is built. Field names of audit and authentication log
records: unknown (not stated on the page read).

## Latency and granularity

Retention is documented as 30 days ("The Compliance Logs Platform retains data for 30 days").
Delivery latency, time grain and subject level: unknown. Unknown stays unknown, never zero.

## Rate limits

not found (unknown). The page states none.

## Cloud availability

Not stated for any cloud, region or data-residency option. The descriptor lists Commercial only and
makes no request. A Government deployment is never routed to a ChatGPT endpoint; no Government data
is bridged to Commercial.

## Content fields present and dropped

None are received, because the connector makes no request. Conversation message logs hold prompts,
responses and file content; the "Conversation messages" permission is never requested. If audit or
authentication logs are built later they are parsed with an allowlist that keeps only a pseudonymous
principal, an event type, a time and counts, and drops email, name, user id and IP address.

## Degradation if absent

The descriptor reports `not_built` with the reason above, and the Coverage page shows no ChatGPT
Enterprise usage, inventory or audit signal. The connector never substitutes an estimate, and the
OpenAI API platform usage API is never relabelled as ChatGPT Enterprise usage. Closing the gap needs
(a) the Admin API reference paths and event schemas, readable by an authorized workspace admin
(the page returned 403 here), and a copy of that reference recorded in this file; (b) an
Enterprise or Edu workspace with a workspace owner who creates the Admin key; (c) a follow-up PRP.
Recorded OPEN and handed to a follow-up issue. The conditional compliance-metadata item (PRP-124
item 4) and the content item (item 5) did not run.

## Fixtures recorded

none.
