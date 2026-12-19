### Added
- Copilot and MCP governance tools `list_policies`, `list_violations` and `explain_violation` (`govpolicy.read`), plus the draft-only `request_policy_exception` (a HITL review item) and `draft_enforcement_mode_change` (an action intent to confirm in the UI); present only while the governance policy engine is on (PRP-116).
- One `mcp.tool_call` audit record for every NeuroSphere MCP server tool call: tool, outcome, reason, domain ids and a count, never argument values (PRP-116).

### Changed
- MCP `tools/list` for a viewer now includes the three governance reads (PRP-116).

### Security
- Governance tool results are metadata only: no captured content, content reference or principal pseudonym; a schema walk and a canary suite check it (PRP-116).
