/** Every label for the map lives here so tests assert exact text. */
import { formatAbsoluteTime } from "../../design-system";
import type {
  CoverageState,
  Health,
  NodeKind,
  Provenance,
  SizeMetric,
  TruncationReason,
} from "./types";

export const STRINGS = {
  title: "Live map",
  summary: "See which agents use which models, tools and data in this domain.",
  helpLabel: "About the live map",
  helpPseudonyms: "Pseudonyms are shown exactly as served.",
  helpReadOnly: "This view is read-only; nothing here changes anything.",
  helpTable: "The table view shows the same data for keyboard and screen reader use.",
  domainRequiredNext: "Pick a domain in the domain picker at the top of the page.",
  emptyBrowseCatalog: "Browse the catalog",
  domainRequired: "Choose a domain to view its map.",
  loading: "Loading map...",
  mapRegionName: "Agent topology map (WebGL graphic). The table view is the accessible equivalent.",
  viewAsTable: "View as table",
  fitView: "Fit view",
  webglUnavailable:
    "This browser could not start the WebGL map. Use the table view, which shows the same data.",
  errorTitle: "Could not load the map",
  errorBody: "The request failed. This is not an empty map.",
  empty: "No nodes in this domain yet.",
  nodeCount: (nodes: number, edges: number) => `${nodes} nodes, ${edges} edges shown`,
  unknown: "unknown",
  // Motion
  reduceMotion: "Reduce motion",
  reduceMotionSystem: "Reduce motion (set by your system preference)",
  edgeAnimationOn: "Observed edges animate",
  edgeAnimationOffReduced: "Edge animation paused: reduced motion",
  edgeAnimationOffNotLive: "Edge animation paused: live updates not connected",
  edgeAnimationOffDelayed: "Edge animation paused: data delayed",
  edgeAnimationOffUnknown: "Edge animation paused: coverage unknown",
  // Truncation
  truncatedTitle: "Partial view",
  truncatedBody: (reason: string) =>
    `Not every node is shown (${reason}). Expand a cluster or load more to see further.`,
  loadMore: "Load more",
  loadingMore: "Loading more...",
  budgetReached: "The 2000-node display budget is reached. No more nodes can be loaded.",
  loadMoreFailed: "Could not load more. Try again.",
  // Legends
  legendHeading: "Legend",
  sizeBy: "Size by",
  colourBy: "Colour by health",
  nodeKinds: "Node types",
  edgeStyles: "Edge styles",
  clusterSizeNote: "Clusters are sized by member count.",
  unknownLegend: "no data (never shown as 0)",
  // Panel
  panelHeading: "Selected node",
  panelClose: "Close",
  expandCluster: "Expand cluster",
  members: (n: number) => `${n} members`,
  facetsHeading: "Attributes",
  recentErrors: "Recent errors",
  recentErrorsNone: "No errors recorded in the window",
  recentErrorsUnknown: "Error data unknown",
  errorCount: (n: number) => `${n} failed ${n === 1 ? "request" : "requests"}`,
  errorRate: (rate: number) => `error rate ${(rate * 100).toFixed(1)}%`,
  lastErrorAt: (at: string) => `last error ${formatAbsoluteTime(at)}`,
  facetEnvironment: "Environment",
  facetCloud: "Cloud",
  facetTags: "Tags",
  facetHealth: "Health",
  facetNone: "none",
  healthInferred: "inferred from dependents",
  linksHeading: "Related views",
  linkCost: "Cost dashboard",
  linkLatency: "Latency dashboard",
  linkRecommendations: "Recommendations",
  linkReplay: "Trace replay",
  // Live
  liveConnecting: "Live updates: connecting",
  liveLive: "Live updates: connected",
  liveReconnecting: "Live updates: connection lost, reconnecting",
  liveDisconnected: "Live updates: disconnected. The map is a snapshot and is not updating.",
  liveUnavailable: "Live updates could not start. The map is a snapshot and is not updating.",
  liveUnauthenticated: "Live updates: sign-in expired. The map is a snapshot and is not updating.",
  accessRevoked:
    "Access revoked: your access to this domain was revoked or is not permitted. The map data has been removed from this view.",
  liveRevoked:
    "Live updates stopped: your access to this domain was revoked or is not permitted. The map is a stale snapshot.",
} as const;

export const KIND_LABEL: Readonly<Record<NodeKind, string>> = {
  person: "Person",
  agent: "Agent",
  sub_agent: "Sub-agent",
  model: "Model",
  source: "Source",
  service: "Service",
  tool: "Tool",
  mcp_server: "MCP server",
  cluster: "Cluster",
};

/** Text label for a kind; a kind from a newer server shows as its raw name, never blank. */
export function kindLabel(kind: string): string {
  return (KIND_LABEL as Readonly<Record<string, string | undefined>>)[kind] ?? kind;
}

/** Shape name for the legend and screen readers, per map-only kind. */
export const KIND_SHAPE_TEXT: Readonly<Record<"service" | "tool" | "mcp_server", string>> = {
  service: "pentagon",
  tool: "cross",
  mcp_server: "octagon",
};

export const SIZE_METRIC_LABEL: Readonly<Record<SizeMetric, string>> = {
  tokens: "Tokens",
  context_size: "Context size",
  frequency: "Frequency",
  latency_p95_ms: "Latency (p95 ms)",
  error_rate: "Error rate",
};

export const HEALTH_LABEL: Readonly<Record<Health, string>> = {
  ok: "Healthy",
  degraded: "Degraded",
  failing: "Failing",
  unknown: "Unknown",
};

export const PROVENANCE_LABEL: Readonly<Record<Provenance, string>> = {
  observed: "Observed (solid; animated when motion is allowed)",
  declared: "Declared (dashed, static)",
  inferred: "Inferred (dotted, static)",
};

export const TRUNCATION_REASON_LABEL: Readonly<Record<TruncationReason, string>> = {
  node_budget: "node budget reached",
  edge_budget: "edge budget reached",
  scan_limit: "scan limit reached",
  traversal_incomplete: "traversal incomplete",
  timeout_ms: "query timed out",
};

export function coverageText(
  state: CoverageState,
  lagSeconds: number | null,
  asOf: string | null,
): string {
  const asOfText = asOf !== null ? ` (as of ${formatAbsoluteTime(asOf)})` : "";
  switch (state) {
    case "complete":
      return `Coverage complete${asOfText}`;
    case "partial":
      return `Partial coverage: some data is missing${asOfText}`;
    case "delayed":
      return lagSeconds !== null
        ? `Delayed: data is ${Math.round(lagSeconds)} s behind${asOfText}`
        : `Delayed: lag is not known${asOfText}`;
    case "unknown":
      return `Coverage unknown${asOfText}`;
  }
}
