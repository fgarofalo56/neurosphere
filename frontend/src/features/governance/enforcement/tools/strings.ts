/** Copy for the tool-call guard rows (PRP-113 item 6). Plain words; the block is NeuroSphere's own. */
export const TOOL_STRINGS = {
  heading: "Tool and MCP bindings",
  statement: "Blocks NeuroSphere's own tool calls only",
  statementDetail:
    "These bindings decide the copilot's tool calls, calls to NeuroSphere's MCP server and NeuroSphere's calls to registered external MCP servers. Tool calls inside other agents and assistants are not seen.",
  loading: "Loading tool and MCP bindings",
  empty: "No tool or MCP bindings in this domain",
  emptyNext: "Publish a policy with a data sensitivity access rule to create them.",
  disabled:
    "The tool-call guard is switched off in this deployment: tool calls run without the policy decision.",
  point: "Point",
  policy: "Policy",
  mode: "Mode",
  target: "Applies to",
  targetAll: "Every tool at this point",
  last24h: "Last 24 hours",
  counts: (c: { allow: number; audit: number; deny: number }): string =>
    `${c.deny} denied, ${c.audit} would deny, ${c.allow} allowed`,
  points: {
    tool_call: "Copilot tool calls",
    mcp_server: "NeuroSphere MCP server",
    mcp_client: "Outbound MCP calls",
  } as Record<string, string>,
  modes: { off: "Off", audit: "Audit", enforce: "Enforce" } as Record<string, string>,
};
