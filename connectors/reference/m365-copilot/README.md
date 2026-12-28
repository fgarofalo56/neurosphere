# neurosphere-connector-m365-copilot

Estate connector for Microsoft 365 Copilot (kind `m365_copilot`, mode `read`, PRP-122). Commercial
only. It reads two documented signals and builds nothing else; the facts, URLs and retrieval dates
are in `docs/connectors/verification/m365-copilot.md`.

Covered:

- Usage and adoption: the Microsoft Graph v1.0 Copilot usage report (`Reports.Read.All`, application
  permission, admin consent). Reduced to counts: active users overall and per Copilot app, and
  prompts submitted when the report has that column. `seats_assigned` is always unknown (null).
- Interaction audit metadata: the Office 365 Management Activity API, content type `Audit.General`,
  `CopilotInteraction` records (`ActivityFeed.Read`). Reduced to counts per one-hour availability
  window: interactions, interactions by Copilot app, interactions through an agent, distinct users.
  Nothing per user, file, thread, agent or text is kept.

Not covered: Copilot Studio agent inventory (agent inventory: not available, because the Power
Platform inventory API is delegated-user only and returns 403 to workload identities), prompt and
response text, Government clouds, GCC tenants, blocking or policy enforcement inside Microsoft 365.

How to enable: grant the managed identity `Reports.Read.All` (Graph) and `ActivityFeed.Read`
(Office 365 Management APIs) with admin consent, turn on unified audit logging, start the
`Audit.General` subscription (the connector never starts it; the first blobs can take up to 12
hours), then create one `m365_copilot` config with `tenant_id`, a managed-identity credential and
optionally `usage_period` (D7, D28, D90, D180), `usage_enabled` and `audit_enabled`.

Settings are on unless set to false. One report is emitted per usage refresh and per non-empty
audit window; the period of an audit report is the window in which Microsoft made the content
available, not the time of the events. A window over the blob or page cap is read again in slices
when the run has requests left, and is otherwise a recorded gap (`audit_window_truncated`). Hours
older than the 6-day lookback are a recorded gap too (`retention_gap`). The operator live gate is `live_check.py` (refuses without
`NS_LIVE_APPROVED=1`, a budget, an operator and a tenant).
