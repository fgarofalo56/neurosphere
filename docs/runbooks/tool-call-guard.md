# Tool-call guard (copilot and MCP)

Status date: 2026-12-17. This runbook covers PRP-113: how a published governance policy decides
the tool calls NeuroSphere itself makes or serves and what that blocks. The off switch is near
the end.

Verification status: verified in tests against the in-memory policy stores, the in-process
copilot and MCP server stacks and a fake MCP transport. No live environment has run it.

## What is blocked, and where

The guard blocks NeuroSphere's own tool calls only. It runs inside the NeuroSphere API process, so
at these three points a deny is a real block:

| Point | Calls it decides |
|---|---|
| `tool_call` | Every tool the copilot runs in a chat turn (search, cost, recommendations, timeline, graph and the other registry tools). |
| `mcp_server` | Every tool an MCP client calls on NeuroSphere's MCP server, and the `neurosphere://recommendations/recent` resource (it runs the `list_recommendations` tool). |
| `mcp_client` | Every outbound call NeuroSphere makes to a registered external MCP server's tool. A deny happens before any connection is opened. |

It does not see tool calls inside third-party agents, SaaS assistants or a customer's own
workloads. Those have no hook NeuroSphere controls.

Not covered yet: saved-report runs (`reports/service.py`) execute the same registry tools
without the guard. See the open items at the end.

## How a call is decided

The decision runs after the registry has refused unregistered tools, scope-shaped arguments,
undeclared arguments and schema errors, and before the handler runs. It uses only the
server-derived identity scope, the tool name and the tool's catalog edges. Tool arguments never
reach the decision, the audit record, a log line or a metric.

1. The guard reads the enforcement bindings of the point for the caller's customer. A binding
   counts when it is in the caller's cloud, its domain is one the caller's scope holds (the
   customer-control domain counts for customer-wide policies), its mode is not `off`, and its
   target is empty or names this tool (or, for `mcp_client`, this tool or its server).
2. No binding counts: the call runs as it did before PRP-113 and nothing is recorded.
3. Otherwise the PRP-105 decider evaluates the policy against the tool as subject, with the
   data assets the tool reads or writes in the catalog.
4. A match in an `audit` binding lets the call run and writes a would-deny. A match in an
   `enforce` binding refuses the call with `forbidden`, reason `policy_denied`, naming the
   policy and rule ids only. An approved PRP-105 exception for the subject and rule turns the
   deny into an allow.

Today the rule kind that binds to these points is `data_sensitivity_access`.

Each call is decided when it is invoked. Bindings and the policy snapshot are cached in memory
for the decider's cache lifetime (`EnforcementSetting.decision_cache_ttl_seconds`, 60 s by
default; see the governance policy runbook), so a mode
change applies to calls made after the next refresh without a restart.

## Subject ids

The guard decides with these catalog ids as the subject (a binding `target` names one of them):

| Call | Tool id | Server id |
|---|---|---|
| Built-in tool `name` | `{cloud}:{customer}:neurosphere:tool:{name}` | none |
| External MCP tool `tool` on registered server `server` | `{cloud}:{customer}:neurosphere:tool:{server}/{tool}` | `{cloud}:{customer}:neurosphere:mcp_server:{server}` |

Names are lowercased and any character outside letters, digits and `._/=-` becomes `-`. The
tool's data assets come from its `reads` and `writes` edges in the catalog, so a policy matches
only a tool registered there with those edges.

## Moving a binding to enforce

Publishing a policy (an approved `policy_publish` intent, PRP-108) creates its `tool_call`,
`mcp_server` and `mcp_client` bindings in `audit` mode. Watch the would-deny counts on the
`/governance/enforcement` page and the `govpolicy.decide` records first. Then propose an
`enforcement_mode_change` to `enforce` for the binding from the policy page; it needs its own
approval like any other action. To stop blocking, approve a change back to
`audit` or `off`.

## When the decision is unavailable

If the policy stores cannot be read and the cached snapshot is older than allowed:

| Binding mode | Result |
|---|---|
| `enforce` | Deny with `policy_unavailable` (fail closed). |
| `audit` | Allow, counted as `tool_guard_degraded`. |
| Bindings never loaded | Deny with `policy_unavailable`. |

None of these raise an error into the copilot stream or the MCP session: the copilot turn ends
`denied`, the MCP tool returns a `forbidden` tool error.

## Records

Every deny and would-deny writes a `govpolicy.decide` audit record on the governance policy
chain (channel `chat` for `tool_call`, `mcp` otherwise). The detail holds the effect, the point
and the rule ids; the subject is the tool or server id with a digest of the decision state.
Allows are counted in process, not written.

## Routes and permissions

Both under `/api/v1/governance/enforcement/tools/domains/{domain}`, both need `govpolicy.read` in
`{domain}`, and both are read-audited.

| Route | Returns |
|---|---|
| `GET .../bindings` | The domain's `tool_call`, `mcp_server` and `mcp_client` bindings, their capability and the guard's last-24-hour counts at each point. |
| `GET .../decisions/summary` | Counts by effect, point and tool in the domain over the last 24 hours. |

The counts come from this API instance's in-process counters (bounded, reset at restart). The
audit chain is the durable record. No route changes a binding's mode: that is PRP-108's
`enforcement_mode_change` action. The `/governance/enforcement` page shows the three rows with the
statement "blocks NeuroSphere's own tool calls only".

## Switching it off

Set `NS_TOOL_GUARD_ENABLED=false` and restart the API. The `tool_guard` component reports
`disabled`, a startup warning says tool calls run without the policy decision, and every call
behaves as it did before PRP-113. The routes still answer, with `guard_state` `disabled`. The
guard is also `disabled` when the governance policy engine is off (`NS_GOVPOLICY_ENABLED=false`).

## Open items

- Saved-report runs call registry tools without the guard. Closing that path needs the
  composition in `runtime/builders/planes.py`, which PRP-113 may not edit.
- The external MCP server id in a decision is derived from the registered server id; it is not
  linked to a catalog `mcp_server` entity.
