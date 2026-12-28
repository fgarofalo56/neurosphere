# Verification: m365-copilot

Connector kind `m365_copilot` (PRP-122). Status date: 2026-12-19. The Microsoft Learn pages below
were fetched on 2026-12-19 by the PRP-122 orchestrator and by the implementer through the Learn
MCP tool. Nothing on this page comes from memory. A fact that was not fetched is written
`not fetched (OPEN)` and the connector does not depend on it; a signal the documentation does not
have is written `not found`.

Outcome of the design's unverified assumption U-12 ("Microsoft 365 Copilot has admin usage reports
and an audit or compliance API for interactions; Copilot Studio agents are listable by an admin
API"):

| Signal | Decision | Reason |
|---|---|---|
| Usage and adoption aggregates | build | Documented Microsoft Graph v1.0 report, application permission `Reports.Read.All`, Global (Commercial) cloud only |
| Copilot Studio agent inventory | do not build (`not_built`) | The Power Platform inventory query action is documented as delegated-user only and returns HTTP 403 for service principals and managed identities. No workload-identity path is documented. The PRP allows no operator-delegated mode. |
| Interaction audit metadata | build, as aggregates only | Documented Office 365 Management Activity API, content type `Audit.General`, record `CopilotInteraction`, permission `ActivityFeed.Read`. Only counts leave the connector. |
| Prompt and response text | do not build, never fetched | The audit record carries no prompt or response text; the connector requests none and drops every field it does not list under "Fields used". |
| Microsoft 365 Copilot cost-management APIs | out of scope | Separate APIs, not asked for by the PRP. |

## Source URLs and retrieval date

All retrieved 2026-12-19.

| Signal | Source |
|---|---|
| Usage report, Graph v1.0 and beta (endpoint, period, fields, response, permissions, cloud table) | https://learn.microsoft.com/microsoft-365/copilot/extensibility/api/admin-settings/reports/copilotreportroot-getmicrosoft365copilotusageuserdetail |
| Beta older path (not used) | https://learn.microsoft.com/graph/api/reportroot-getmicrosoft365copilotusageuserdetail?view=graph-rest-beta |
| Report authorization and de-identification | https://learn.microsoft.com/graph/reportroot-authorization , https://learn.microsoft.com/graph/api/resources/report?view=graph-rest-1.0 |
| Admin-center Copilot usage report in Government clouds (UI, not API) | https://learn.microsoft.com/microsoft-365/admin/activity-reports/activity-reports?view=o365-worldwide |
| Copilot Studio agent inventory (preview) | https://learn.microsoft.com/microsoft-copilot-studio/admin-agent-inventory |
| Power Platform inventory, API and schema | https://learn.microsoft.com/power-platform/admin/power-platform-inventory , https://learn.microsoft.com/power-platform/admin/inventory-api , https://learn.microsoft.com/power-platform/admin/inventory-schema |
| Office 365 Management Activity API reference | https://learn.microsoft.com/office/office-365-management-api/office-365-management-activity-api-reference |
| Management Activity API troubleshooting | https://learn.microsoft.com/office/office-365-management-api/troubleshooting-the-office-365-management-activity-api |
| Copilot interaction audit schema | https://learn.microsoft.com/office/office-365-management-api/copilot-schema |
| Copilot audit overview | https://learn.microsoft.com/purview/audit-copilot |

The pages are Microsoft Learn pages; their own revision dates were not captured by the fetch, so
the retrieval date is the only date recorded (OPEN: page revision dates).

## Endpoints or reports found

| Signal | Documented endpoint | Build |
|---|---|---|
| Usage aggregates | `GET https://graph.microsoft.com/v1.0/copilot/reports/getMicrosoft365CopilotUsageUserDetail(period='{period}', version={version})`. The period is sent in single quotes (unquoted it returned 400 in the live read of 2026-12-28; checked on https://learn.microsoft.com/microsoft-365/copilot/extensibility/api/admin-settings/reports/copilotreportroot-getmicrosoft365copilotusageuserdetail, 2026-12-28, which also states Global service only, not US Government L4 or L5). `period` is `D7`, `D28`, `D90`, `D180` or `ALL`; `version` is optional, the supported value is `v2` (default). The v1.0 response is `200 OK` with a CSV stream (`application/octet-stream`), one row per user. | build: `period` D7, D28, D90 or D180 (setting `usage_period`, default D28); `ALL` is not requested |
| Usage aggregates, beta | `GET https://graph.microsoft.com/beta/copilot/reports/getMicrosoft365CopilotUsageUserDetail(...)` returns JSON; also a beta by-date report | do not build: documented as "not supported in production" |
| Copilot Studio agents | Power Platform inventory API, resource type `microsoft.copilotstudio/agents`, token for resource `https://api.powerplatform.com/`; also the Power Platform admin center, the Power Platform for Admins V2 connector, PAC CLI (preview) and the Azure Resource Graph table `PowerPlatformResources` | do not build: see decision table. Azure Resource Graph with a service principal: not verified (OPEN). |
| Interaction audit | Management Activity API: `GET {root}/subscriptions/content?contentType=Audit.General&startTime={start}&endTime={end}&PublisherIdentifier={id}` lists blobs (`contentType`, `contentId`, `contentUri`, `contentCreated`, `contentExpiration`); `GET {contentUri}` returns a JSON array of audit records. `{root}` is `https://manage.office.com/api/v1.0/{tenant_id}/activity/feed`. Paging: a `NextPageUri` response header while more results remain. | build |
| Audit subscription | `POST {root}/subscriptions/start?contentType=Audit.General` | do not build: starting a subscription changes tenant state and is throttled (15 minutes between start requests). The operator starts it (runbook); the connector reports `audit_subscription_missing` when none exists. |

The Government usage report and Government audit routes are in "Cloud availability".

## Permissions and admin roles

| Signal | Permission (documented) | Admin consent |
|---|---|---|
| Usage report | Microsoft Graph `Reports.Read.All`, application or delegated; documented as the least privileged option with no lower alternative | required (operator step) |
| Audit | Office 365 Management APIs `ActivityFeed.Read` ("Read activity data for your organization"); the token must carry the claim and its tenant id must equal the tenant id in the URL (error AF20010 otherwise) | required (operator step) |

Delegated callers need a limited admin role (Company Administrator, AI Administrator, Exchange
Administrator, SharePoint Administrator, Lync Administrator, Teams Service Administrator, Teams
Communications Administrator or Reports Reader). The connector uses application permissions
through a managed identity and never asks for a delegated sign-in. Audit access needs unified
audit logging switched on for the organisation. Admin roles that grant the audit read to a
person: not fetched (OPEN, not needed for an application permission).

Report de-identification: user principal names, display names, groups and sites are concealed by
default and `adminReportSettings` controls it. NeuroSphere never asks a customer to turn
concealment off and never reads those two columns at all.

## Licence or plan required

- The usage report returns data only for users who have a Microsoft 365 Copilot licence.
  Unlicensed Copilot Chat usage is not in Graph reports; the documented alternatives are the admin
  centre report, the Microsoft Purview audit log, `Search-UnifiedAuditLog`, or the Management
  Activity API (which this connector reads for interactions).
- Audit: unified audit logging must be enabled. The licence or audit plan, and audit retention
  needed for Copilot records: not fetched (OPEN).
- Copilot Studio agent inventory: preview feature; classic (V1/PVA) bots are not included. Not
  built here.

## Fields used

Only these vendor fields are read. Anything else in a payload is never modelled and is dropped at
parse time (see "Content fields present and dropped").

Usage report (CSV header names, matched case-insensitively):

| Vendor column | Used for |
|---|---|
| `Report Refresh Date` | period end (UTC date) |
| `Report Period` | cross-check of the requested period (a mismatch makes the report unreadable) |
| `Last Activity Date` | a row counts as active when this date is inside the period |
| `Copilot Chat Last Activity Date`, `Microsoft Teams Copilot Last Activity Date`, `Word Copilot Last Activity Date`, `Excel Copilot Last Activity Date`, `PowerPoint Copilot Last Activity Date`, `Outlook Copilot Last Activity Date`, `OneNote Copilot Last Activity Date`, `Loop Copilot Last Activity Date` | per-app active user counts (feature tokens `copilot-chat`, `teams`, `word`, `excel`, `powerpoint`, `outlook`, `onenote`, `loop`) |
| `Prompts submitted for all apps` | summed into `interactions`; listed in the documented field list but absent from the documented CSV example, so a missing column gives `interactions` null (OPEN: confirm the header at the live run) |

The v1.0 CSV is per user. The connector counts rows and dates in memory and emits aggregates only.
`seats_assigned` is emitted as null: the report lists enabled users but the page does not say the
row count is the seat count. The field `Active Usage Days for all apps` and the other
"Prompts submitted" and "Copilot Chat (work/web)" columns are not used. Documented header
spellings other than the example CSV: not fetched (OPEN).

Audit record (`Operation` equals `CopilotInteraction`, `RecordType` 261, `Workload` `Copilot`):

| Vendor field | Used for |
|---|---|
| `Operation`, `RecordType`, `Workload` | select Copilot interaction records; every other record in `Audit.General` is counted as skipped and dropped |
| `UserId` | pseudonymised with `ctx.pseudonymize` and used only to count distinct users in memory; never emitted |
| `CopilotEventData.AppHost` | feature token of the interaction count; only values in the documented list are kept (Bing, Teams, Outlook, Office, DevUI, BashTool, Word, Excel, PowerPoint, OneNote, SharePoint, Loop, Whiteboard, M365App, M365AdminCenter, Planner, VivaEngage, VivaCopilot, Stream, Assist365, VivaGoals); anything else counts as `other` |
| `AgentId` (a Copilot Studio or declarative agent identifier) | only whether it is non-empty, to count interactions that went through an agent (feature `agents`); the identifier itself is never emitted |

Fields the page documents but this connector does not read: `CreationTime`, `Id`, `ThreadId`,
`Messages` (ids and sizes only, no text), `AISystemPlugin`, `ModelTransparencyDetails`,
`ClientRegion`, `ClientIP`, `AgentName`, `AgentVersion`, `AppIdentity`, `JailbreakDetected`. The
facts file lists `AgentId`, `AgentName`, `AppIdentity`, `AgentVersion` and `JailbreakDetected`;
the schema page fetched for this file does not show them (OPEN: confirm field names at the live
run). No per-user, per-thread or per-agent row is emitted.

## Latency and granularity

- Usage report: per user, over the previous `n` days; refresh latency not fetched (OPEN). The
  connector declares granularity `period_total` (the vendor's own aggregation over the period) and
  never re-buckets.
- Audit: events are grouped into blobs by the time the content became available, not by event
  time; blobs and the events in them are not in order; the first blobs can take up to 12 hours to
  appear after a subscription starts; a content list window is at most 24 hours and its start at
  most 7 days in the past (AF20030, AF20055); content older than 7 days cannot be retrieved
  (AF20051). The connector reads fixed one-hour availability windows (start inclusive, end
  exclusive, as documented) and reports each window as `period_total`. The period is the
  availability window, not the event time. Event-to-availability latency for Copilot records: not
  fetched (OPEN). Because the windows are keyed on availability, an event that arrives late is in
  a later window and is not lost when the watermark passes an empty one, so no recent hours are
  held back (checked in the PRP-122 follow-up, #600). A window over the blob or page cap is read
  again in halves down to 15 minutes and reported as one hour, after every other window of the run
  has been read. It is a recorded gap when a 15-minute slice is still over the cap, when a slice
  cannot be read, or when the requests left for slices do not cover it.

## Rate limits

- Management Activity API: tenant-level baseline of 2,000 requests per minute, modelled on seat
  count (E5 about twice non-E5) with a cap; error code AF429; the response rate is not guaranteed.
  The `PublisherIdentifier` parameter gives a dedicated quota; the connector sends the tenant id
  as `PublisherIdentifier` because the customer is both publisher and consumer (OPEN: the
  documentation describes the publisher as the vendor writing the code).
- Graph reports throttling and `Retry-After`: not fetched (OPEN). The connector never retries in
  process: on HTTP 429 it stops the run with reason `rate_limited` and a numeric `Retry-After`
  header, when present, only sets the runner's back-off (60 seconds when absent).
- Per-run budget of the connector: at most 120 HTTP requests (of which at most 80 for reading
  over-cap windows again in slices), 24 availability windows, 40
  blobs per window, 5 listing pages per window and 8 MiB per response.

## Cloud availability

- Usage report, Graph v1.0: Global service yes; US Government L4 no; US Government L5 (DoD) no;
  China operated by 21Vianet no. The beta version lists L4 and L5 as available but beta is not
  supported in production and is not used. Government usage via Graph v1.0: not available.
- Management Activity API: documented roots exist for Enterprise (`manage.office.com`), GCC
  (`manage-gcc.office.com`), GCC High (`manage.office365.us`) and DoD
  (`manage.protection.apps.mil`); GCC High and DoD authorise through
  `https://login.microsoftonline.us`. Whether `CopilotInteraction` records flow in each
  Government cloud is not confirmed (OPEN).
- Result: `supported_clouds` is `commercial` only. A Government config is refused with
  `connector_cloud_unsupported`; nothing is sent to a Commercial endpoint for Government data.
  GCC tenants (Commercial Entra with the GCC audit host) are not built (OPEN).
- Copilot Studio inventory availability in Government: not found (OPEN).

Hosts the connector may call: `graph.microsoft.com`, `manage.office.com`. Managed-identity token
scopes: `https://graph.microsoft.com/.default`, `https://manage.office.com/.default`.

## Content fields present and dropped

- Usage report: `User Principal Name` and `Display Name` (concealed by default) are never read.
  No other column carries text.
- Audit record: `CopilotEventData.AccessedResources` (file names, `SiteUrl`, item ids, sensitivity
  label ids, document references), `CopilotEventData.Contexts` (resource ids and URLs, as shown in
  the documented example), `PolicyDetails` text, `ThreadId`, message ids, plugin names and ids,
  `ClientIP`, `UserId` and agent names and ids are all dropped. Prompt and response text is not in
  the audit record and is only reachable through eDiscovery or DSPM for AI, which this connector
  never calls.
- The parse step reads each record through a fixed allow-list of the keys under "Fields used";
  nothing outside the list is copied into any model, output, log or status document.
- Default configuration: metadata only (`content_mode` off). No content-capture item is built.

## Degradation if absent

| Condition | Reason code | Coverage |
|---|---|---|
| Config domain is not Commercial | `connector_cloud_unsupported` | no read at all |
| Credential is not a managed identity, or the token is refused | `connector_credential_unavailable` | no read at all |
| HTTP 401 or 403 from either host | `m365_consent_missing` | that signal unavailable |
| Audit subscription absent (AF20022) or disabled (AF20023) | `audit_subscription_missing`, `audit_subscription_disabled` | audit unavailable, usage still read |
| HTTP 429 | `rate_limited` | run stops, runner backs off |
| Vendor 5xx, an unreadable body, an oversized body | `m365_vendor_error` | signal unavailable |
| A window exceeding the blob or page cap | `audit_window_truncated` | the window is not emitted; the gap is counted and the watermark moves past it |
| A resume point older than the 6-day lookback | `retention_gap` | the hours in between are not read |
| Copilot Studio agent inventory | none read | coverage expects 3 signals (usage, audit, agent inventory) and the inventory is never counted as answered, so coverage is always partial. No agent is created. The Coverage page shows "agent inventory: not available" (delegated-only API). |

Unknown is null in every metric, never 0. A partial read is never reported as complete.

## Fixtures recorded

None recorded from a real tenant. The synthetic fixtures under
`connectors/reference/m365-copilot/tests/m365_tests/fixtures/` are built from the shapes in the
documentation (the CSV header list and example row of the usage report page, and the
`CopilotInteraction` examples of the schema page) with fake values only. Real payloads come only
from the operator-gated run (`live_check.py`, PRP-136) and must be scrubbed before any commit.
