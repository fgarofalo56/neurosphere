### Added
- A governance policy decision before every copilot tool call, every NeuroSphere MCP server tool call and every outbound call to a registered external MCP server: `audit` bindings let the call run and write a `govpolicy.decide` would-deny record, `enforce` bindings refuse it with `forbidden` `policy_denied` before the handler or the connection runs (PRP-113).
- Component `tool_guard` and setting `NS_TOOL_GUARD_ENABLED` (default true; `false` removes the hook and logs a startup warning) (PRP-113).
- Routes `GET /api/v1/governance/enforcement/tools/domains/{domain}/bindings` and `.../decisions/summary`, and tool, MCP-server and MCP-client rows on the `/governance/enforcement` page with the statement "blocks NeuroSphere's own tool calls only" (PRP-113).

### Security
- Tool arguments never reach the decision, the audit record, logs, metrics or the error body; an `enforce` binding whose decision is unavailable denies with `policy_unavailable` (PRP-113).
