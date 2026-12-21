# MCP reference

> Generated file. Do not edit; run `uv run python docs/reference/generate.py`.
> Source commit: `f99882e6b30af685fdee82eba528836a49018a96`. Generated: 2026-12-20.
> Sources: `services/api/neurosphere_api/mcp/server/` and the live tool registry.

The NeuroSphere MCP server exposes bounded structured tools and read-only resources over streamable HTTP with OAuth 2.1 resource-server auth. Every call re-derives the caller's `IdentityScope` server-side; scope-shaped arguments (domain, customer, tenant, scope) are refused, never consulted. There is **no confirm, execute or approve tool**: an agent can draft and present a confirmation, a human confirms in the UI or REST API through the same durable action executor. Annotations are client hints, never authorization.

Behaviour against live identity providers and provider backends is covered by live gates; this page documents the registered surface only and does not assert live verification.

## Tools

| Tool | Scope requirement | Read-only | Idempotent |
|---|---|---|---|
| `draft_action` | `action.propose` | no | yes |
| `draft_enforcement_mode_change` | `action.propose` | no | yes |
| `explain_violation` | `govpolicy.read` | yes | yes |
| `get_action_status` | `data.read` | yes | yes |
| `get_cost_summary` | `data.read` | yes | yes |
| `list_policies` | `govpolicy.read` | yes | yes |
| `list_recommendations` | `data.read` | yes | yes |
| `list_violations` | `govpolicy.read` | yes | yes |
| `present_action_confirmation` | `action.propose` | no | no |
| `request_policy_exception` | `action.propose` | no | no |
| `search_catalog` | `data.read` | yes | yes |
| `validate_action` | `action.propose` | no | no |

The scope requirement is the permission checked on the caller's `IdentityScope` (domain-scoped) before the handler runs.

### `draft_action`

Draft (never confirm or execute) an action intent for a catalog target. Returns the intent id, diff, target version and intent hash. A human confirms in the NeuroSphere UI or REST API; this server has no confirm, execute or approve tool. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `action.propose`
- Arguments: `action_kind` (`string`, required), `evidence` (array of `EvidenceRef`), `idempotency_key` (`string` or `null`), `proposed_diff` (`ProposedDiff`, required), `target` (`TargetRef`, required), `target_version` (`string`, required)

### `draft_enforcement_mode_change`

Draft (never confirm or execute) a change of one enforcement binding's mode. A human confirms it in the NeuroSphere UI. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `action.propose`
- Arguments: `binding_id` (`string`, required), `mode` (`string`, required)

### `explain_violation`

Explain one policy violation by id: rule kind and parameters, subject, evidence references, first and last seen, occurrence count and exception status. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `govpolicy.read`
- Arguments: `violation_id` (`string`, required)

### `get_action_status`

Current state of an action intent in the caller's readable domains. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `data.read`
- Arguments: `intent_id` (`string`, required)

### `get_cost_summary`

Cost, latency or error aggregates that NeuroSphere has ingested for the caller's readable domains (coverage depends on the configured connectors). Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `data.read`
- Arguments: `metric` (`string`), `query` (`StructuredQuery`, required)

### `list_policies`

List governance policies (latest version: id, status, mode, severity, rule ids and kinds) in the caller's readable domains. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `govpolicy.read`
- Arguments: `limit` (`integer`), `policy_id` (`string` or `null`), `status` (`string` or `null`)

### `list_recommendations`

List NeuroSphere recommendations in the caller's readable domains. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `data.read`
- Arguments: `query` (`StructuredQuery`, required)

### `list_violations`

List governance policy violations (rule kind, subject, severity, status, counts) in the caller's readable domains. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `govpolicy.read`
- Arguments: `limit` (`integer`), `policy_id` (`string` or `null`), `rule_kind` (`string` or `null`), `severity` (`string` or `null`), `status` (`string` or `null`)

### `present_action_confirmation`

Bind the confirmation hash and expiry of a validated intent you drafted, for a human to confirm in the NeuroSphere UI or REST API. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `action.propose`
- Arguments: `intent_id` (`string`, required)

### `request_policy_exception`

Request (never approve) a time-boxed exception for one open violation. A reviewer decides it in the NeuroSphere review queue. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `action.propose`
- Arguments: `expiry_days` (`integer`, required), `reason_code` (`string`, required), `violation_id` (`string`, required)

### `search_catalog`

Search NeuroSphere catalog entities (agents, models, deployments and other registered entities) in the caller's readable domains. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `data.read`
- Arguments: `query` (`StructuredQuery`, required)

### `validate_action`

Run the prerequisite checks and a dry run for an intent you drafted. Results are limited to the caller's server-derived scope; scope, domain and customer arguments are refused.

- Scope requirement: `action.propose`
- Arguments: `intent_id` (`string`, required)

## Resources

| Name | URI | MIME type | Description |
|---|---|---|---|
| `about` | `neurosphere://mcp/about` | `text/markdown` | What this MCP server exposes and what it does not. |
| `recent-recommendations` | `neurosphere://recommendations/recent` | `application/json` | Recent recommendations in the caller's readable domains. |
| `current-scope` | `neurosphere://scope/current` | `application/json` | The caller's server-derived scope (domains and permissions). |

## Related surfaces

- MCP server administration (register servers, sync tools, approve or revoke a tool) is REST under the `mcp-admin` tag in the [API reference](api.md).
- The MCP client connector in `neurosphere_api.mcp.client` consumes external MCP servers; a synced tool is unusable until an administrator approves it.
