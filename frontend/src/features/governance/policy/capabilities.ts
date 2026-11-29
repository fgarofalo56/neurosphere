import { useGovernanceStatus } from "./data";
import type { EnforcementPoint, PointCapabilityView } from "./types";

/**
 * What each enforcement point can actually block. The server table (`GET /status` `points[]`,
 * from `neurosphere_core.governance.policy.capabilities.ENFORCEMENT_POINT_CAPABILITIES`) is the
 * source; `POINT_CAPABILITIES` mirrors it as the fallback while the status read is loading or
 * failed, and a test pins the two together. Nothing on screen may claim a block this table does
 * not give; detective evaluation blocks nothing. PRP-112 and PRP-113 import this module.
 */
export interface PointCapability {
  readonly can_block: boolean;
  readonly what_it_blocks: string;
  readonly owning_prp: string;
}

export const ENFORCEMENT_POINTS: readonly EnforcementPoint[] = [
  "gateway",
  "tool_call",
  "mcp_server",
  "mcp_client",
  "sdk",
  "budget",
  "registration",
];

export const POINT_CAPABILITIES: Record<EnforcementPoint, PointCapability> = {
  gateway: {
    can_block: true,
    what_it_blocks:
      "Only model traffic through a NeuroSphere-managed APIM gateway in manage mode on NeuroSphere-owned products; Commercial only.",
    owning_prp: "PRP-112",
  },
  tool_call: {
    can_block: true,
    what_it_blocks: "NeuroSphere's own copilot tool calls.",
    owning_prp: "PRP-113",
  },
  mcp_server: {
    can_block: true,
    what_it_blocks: "Calls to NeuroSphere's MCP server tools.",
    owning_prp: "PRP-113",
  },
  mcp_client: {
    can_block: true,
    what_it_blocks: "NeuroSphere's outbound calls to registered external MCP servers.",
    owning_prp: "PRP-113",
  },
  sdk: {
    can_block: false,
    what_it_blocks: "Nothing: cooperative guard in the workload, never a boundary.",
    owning_prp: "PRP-114",
  },
  budget: {
    can_block: false,
    what_it_blocks: "Nothing automatically: proposes a budget_cap_change action for approval.",
    owning_prp: "PRP-115",
  },
  registration: {
    can_block: true,
    what_it_blocks: "Withholds activation of an unapproved AgentVersion inside NeuroSphere only.",
    owning_prp: "PRP-108",
  },
};

/** A point table keyed by point name, from the server or from the mirror. */
export type PointTable = Readonly<Record<string, PointCapability>>;

/** The `sdk` point always reads like this, whatever a table says. */
export const SDK_STATEMENT =
  "Cannot block anything: cooperative, not a control. A guard inside the workload, never a security boundary.";

export const UNKNOWN_POINT_STATEMENT =
  "Unknown enforcement point: no capability statement, so nothing is claimed to be blocked.";

export function isEnforcementPoint(point: string): point is EnforcementPoint {
  return (ENFORCEMENT_POINTS as readonly string[]).includes(point);
}

/** Server `points[]` -> a table keyed by point. */
export function tableFromViews(points: readonly PointCapabilityView[]): PointTable {
  const table: Record<string, PointCapability> = {};
  for (const p of points) {
    table[p.point] = {
      can_block: p.can_block,
      what_it_blocks: p.what_it_blocks,
      owning_prp: p.owning_prp,
    };
  }
  return table;
}

/** Whether the point can block at all; an unknown point cannot. */
export function canBlock(point: string, table: PointTable = POINT_CAPABILITIES): boolean {
  if (point === "sdk") return false;
  return table[point]?.can_block ?? false;
}

/**
 * The capability statement shown beside a point. `sdk` always reads "cooperative, not a
 * control"; a point missing from the table claims nothing.
 */
export function capabilityText(point: string, table: PointTable = POINT_CAPABILITIES): string {
  if (point === "sdk") return SDK_STATEMENT;
  const entry = table[point];
  if (entry === undefined) return UNKNOWN_POINT_STATEMENT;
  return entry.can_block
    ? `Can block: ${entry.what_it_blocks}`
    : `Cannot block: ${entry.what_it_blocks}`;
}

export interface PointCapabilities {
  readonly table: PointTable;
  /** `server` once `/status` answered with a non-empty `points[]`, else the `fallback` mirror. */
  readonly source: "server" | "fallback";
}

/** Prefers the server table; falls back to the mirror while loading or when the read failed. */
export function usePointCapabilities(): PointCapabilities {
  const status = useGovernanceStatus({});
  const points = status.data?.points;
  if (points !== undefined && points.length > 0) {
    return { table: tableFromViews(points), source: "server" };
  }
  return { table: POINT_CAPABILITIES, source: "fallback" };
}
