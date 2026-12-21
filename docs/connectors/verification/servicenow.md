# Verification: servicenow

Ticket target for the `ticket_create` action kind (PRP-133). Every fact below was read on
2026-12-20 from the ServiceNow page cited next to it. Pages that could not be read are listed
with the reason. Community posts and support-portal articles were not used.

## Verdict

Not built. The Table API create and read calls are documented, but the OAuth 2.0 details (grant
types, token endpoint, client setup) could not be read from an official page, and the role that
grants creating `incident` records is not stated. NeuroSphere registers ServiceNow in the ticket
system registry as `not_built` with the reason "OAuth details and incident create role not
verified (docs/connectors/verification/servicenow.md)". A `ticket_create` aimed at ServiceNow is
refused as advisory with that reason, and nothing is stubbed to succeed. A real connector also
needs its own package, lockfile and image changes (PRP-133 clarification 9).

## Source URLs and retrieval date

| Ref | URL | Retrieved | Result |
|---|---|---|---|
| S1 | https://www.servicenow.com/docs/bundle/zurich-api-reference/page/integrate/inbound-rest/concept/c_TableAPI.html (release Zurich, updated July 31, 2025) | 2026-12-20 | read |
| S2 | https://www.servicenow.com/docs/bundle/zurich-api-reference/page/integrate/inbound-rest/concept/c_RESTAPI.html | 2026-12-20 | read |
| - | https://developer.servicenow.com/dev.do#!/reference/api/zurich/rest/c_TableAPI | 2026-12-20 | not readable (JavaScript-only page) |
| - | https://www.servicenow.com/docs/bundle/zurich-platform-security/page/administer/security/concept/c_OAuthApplications.html | 2026-12-20 | HTTP 403 |

## Endpoints or reports found

| Operation | Endpoint | Status | Source |
|---|---|---|---|
| Base path | `/api/now/table/{tableName}`, versioned `/api/now/{api_version}/table/{tableName}`; instance URL `https://<instance>.service-now.com/api/now/table/{tableName}` | Confirmed | S1, S2 |
| Create record | `POST /now/table/{tableName}`; example table `incident` with `short_description`, `assignment_group`, `urgency`, `impact`; returns 201 with the record, or 400, 404 | Confirmed | S1 |
| Get record | `GET /now/table/{tableName}/{sys_id}`; 200, 404 | Confirmed | S1 |
| List or search | `GET /now/table/{tableName}` with `sysparm_query` (encoded query); invalid query parts are ignored by default | Confirmed | S1 |
| Paging | `sysparm_limit` (default 10000), `sysparm_offset`; `Link` and `X-Total-Count` headers | Confirmed | S1 |
| Close or delete | not researched for PRP-133 (not built) | not found | - |

## Permissions and admin roles

"The calling user must have sufficient roles to access the data in the table specified in the
request" (S1); access is governed by per-table ACLs (S2). The specific role that grants creating
and reading `incident` records: not found. `sysparm_query_no_domain` needs `admin` or
`query_no_domain_table_api` (S1).

## Licence or plan required

Not found on S1 or S2.

## Fields used

None (not built). The fields a future connector would set are listed under Endpoints.

## Latency and granularity

Synchronous REST create and read (S1). Granularity would be one record per approved intent.

## Rate limits

Instances can define rate-limit rules that "limit the number of inbound REST API requests
processed per hour", per user, role or all users (S2). Default numbers and the HTTP response when
limited: not found.

## Cloud availability

Not researched on official pages: not found. ServiceNow is not registered in any NeuroSphere
deployment.

## Content fields present and dropped

Not built; nothing is sent. A future connector would use the same fixed ticket template as
GitHub Issues (ids and links only).

## Degradation if absent

Registry status `not_built`, reason as in the Verdict. A `ticket_create` aimed at ServiceNow is
refused with `ticket_system_not_built`.

## Fixtures recorded

None.

## Open items

- OAuth 2.0 grant types, token endpoint and client registration (official security page returned
  HTTP 403; the developer reference is JavaScript-only).
- Role needed to create and read `incident` records.
- Field length limits for `short_description` and `description`.
- Default rate-limit values and the response when limited.
- Cloud, region and Government availability of the Table API.
