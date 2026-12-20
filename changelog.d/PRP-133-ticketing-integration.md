### Added
- GitHub Issues write connector for the `ticket_create` action kind: dry run shows the exact issue, apply creates it, verify reads it back by number, undo closes it with a comment and never deletes it (PRP-133).
- Routes `/api/v1/incidents/{incident_id}/tickets` (panel), `.../draft` and `.../link`: a ticket is rendered from a fixed template over ids and links, checked by the PRP-101 detectors, needs approval by someone other than the requester, and is recorded on the incident as a ticket reference with a timeline entry (PRP-133).
- "Create ticket" panel on the incident detail page for people who hold `incident.manage` (PRP-133).
- Settings `NS_TICKETS_GITHUB_ENABLED`, `NS_TICKETS_GITHUB_REPOSITORY`, `NS_TICKETS_GITHUB_HOST`, `NS_TICKETS_GITHUB_ENTERPRISE_SERVER`, `NS_TICKETS_GITHUB_CREDENTIAL_URI` and `NS_TICKETS_CONSOLE_URL` (PRP-133).
- Verification records for GitHub Issues, ServiceNow and Jira; ServiceNow and Jira are listed as not built with their reasons (PRP-133).

### Security
- `ticket_create` is drafted only by its incident route (the generic, chat and MCP paths are refused) and its maker can never approve it (PRP-133).
