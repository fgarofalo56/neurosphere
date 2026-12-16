import { describe, expect, it } from "vitest";
import {
  LOD_CLUSTERED_MIN_NODES,
  LOD_FULL_MAX_NODES,
  detailLevel,
  haloVisible,
  isCollapsedMember,
  labelMode,
} from "./appearance";
import { HALO_MAX_NODES, MapGraph } from "./mapGraph";
import { NODE_BUDGET, type NodeMetrics, type ViewportNode } from "./types";

const METRICS: NodeMetrics = {
  tokens: 10,
  context_size: null,
  frequency: null,
  latency_p95_ms: null,
  health: "ok",
};

function viewportNode(
  id: string,
  kind: ViewportNode["kind"],
  clusterId: string | null,
  members: number | null = null,
): ViewportNode {
  return {
    id,
    kind,
    label: id,
    cluster_id: clusterId,
    member_count: members,
    metrics: METRICS,
  };
}

/** `clusters` clusters holding `total` nodes in all (clusters included), loaded cluster first. */
function estate(total: number, clusters: number): { graph: MapGraph; clusterIds: string[] } {
  const graph = new MapGraph();
  const clusterIds = Array.from({ length: clusters }, (_, i) => `c${i}`);
  const members = total - clusters;
  const nodes: ViewportNode[] = clusterIds.map((id) =>
    viewportNode(id, "cluster", null, Math.ceil(members / clusters)),
  );
  for (let i = 0; i < members; i++) {
    nodes.push(viewportNode(`a${i}`, "agent", clusterIds[i % clusters] ?? null));
  }
  expect(graph.upsertNodes(nodes)).toBe(0);
  graph.restyle();
  return { graph, clusterIds };
}

function haloCount(graph: MapGraph): number {
  return graph.graph.filterNodes((_, a) => a.halo === "visible").length;
}

describe("level of detail thresholds (PRP-142 scaling rule)", () => {
  it("pins the thresholds", () => {
    expect(LOD_FULL_MAX_NODES).toBe(150);
    expect(LOD_CLUSTERED_MIN_NODES).toBe(400);
    expect(HALO_MAX_NODES).toBe(150);
    expect(NODE_BUDGET).toBe(2000);
  });

  it("classifies the counts at the edges", () => {
    expect(detailLevel(0)).toBe("full");
    expect(detailLevel(150)).toBe("full");
    expect(detailLevel(151)).toBe("reduced");
    expect(detailLevel(400)).toBe("reduced");
    expect(detailLevel(401)).toBe("clustered");
    expect(detailLevel(2000)).toBe("clustered");
    expect(haloVisible("full")).toBe(true);
    expect(haloVisible("reduced")).toBe(false);
    expect(haloVisible("clustered")).toBe(false);
  });

  it("labels only clusters and searched nodes below full detail", () => {
    expect(labelMode("full", "agent", false)).toBe("auto");
    expect(labelMode("reduced", "agent", false)).toBe("hidden");
    expect(labelMode("reduced", "cluster", false)).toBe("visible");
    expect(labelMode("reduced", "agent", true)).toBe("visible");
    expect(labelMode("clustered", "model", false)).toBe("hidden");
  });

  it("collapses members only above the threshold, for a loaded and unexpanded cluster", () => {
    expect(isCollapsedMember("clustered", "agent", "a", "c", true, false)).toBe(true);
    expect(isCollapsedMember("clustered", "agent", "a", "c", true, true)).toBe(false);
    expect(isCollapsedMember("clustered", "agent", "a", "c", false, false)).toBe(false);
    expect(isCollapsedMember("clustered", "cluster", "c", null, false, false)).toBe(false);
    expect(isCollapsedMember("reduced", "agent", "a", "c", true, false)).toBe(false);
  });

  it("150 nodes: everything drawn, halos on, labels left to the renderer", () => {
    const { graph } = estate(150, 5);
    expect(graph.detail).toBe("full");
    expect(haloCount(graph)).toBe(150);
    expect(graph.visibleNodeCount).toBe(150);
    expect(graph.graph.filterNodes((_, a) => a.labelMode !== "auto")).toHaveLength(0);
  });

  it("151 and 400 nodes: halos off, labels for clusters and searched nodes only", () => {
    for (const total of [151, 400]) {
      const { graph } = estate(total, 5);
      expect(graph.detail).toBe("reduced");
      expect(haloCount(graph)).toBe(0);
      expect(graph.visibleNodeCount).toBe(total);
      const labelled = graph.graph.filterNodes((_, a) => a.labelMode === "visible");
      expect(labelled.sort()).toEqual(["c0", "c1", "c2", "c3", "c4"]);
      graph.markSearched("a7");
      expect(graph.graph.getNodeAttribute("a7", "labelMode")).toBe("visible");
      expect(graph.graph.getNodeAttribute("a8", "labelMode")).toBe("hidden");
    }
  });

  it("401 nodes: one node per cluster with its member count", () => {
    const { graph } = estate(401, 8);
    expect(graph.detail).toBe("clustered");
    expect(graph.visibleNodeCount).toBe(8);
    expect(graph.graph.getNodeAttribute("c0", "memberCount")).toBe(Math.ceil((401 - 8) / 8));
    expect(graph.graph.getNodeAttribute("a0", "display")).toBe("hidden");
  });

  it("2000 nodes (the server budget): clusters collapsed, no halos, edges to hidden nodes hidden", () => {
    const { graph, clusterIds } = estate(NODE_BUDGET, 20);
    expect(graph.nodeCount).toBe(NODE_BUDGET);
    expect(graph.remainingBudget).toBe(0);
    expect(graph.detail).toBe("clustered");
    expect(haloCount(graph)).toBe(0);
    expect(graph.visibleNodeCount).toBe(20);
    graph.upsertEdges([
      { id: "e1", source: "a0", target: "c0", provenance: "observed", last_observed_at: null },
      { id: "e2", source: "c0", target: "c1", provenance: "observed", last_observed_at: null },
    ]);
    graph.restyle();
    expect(graph.graph.getEdgeAttribute("e1", "display")).toBe("hidden");
    expect(graph.graph.getEdgeAttribute("e2", "display")).toBe("visible");
    // The budget is the limit: one more node is dropped, not added.
    expect(graph.upsertNodes([viewportNode("extra", "agent", null)])).toBe(1);
    // Expanding a cluster draws its members again (the viewport request with cluster_id fills it).
    const first = clusterIds[0] ?? "";
    graph.markExpanded(first);
    expect(graph.isExpanded(first)).toBe(true);
    expect(graph.graph.getNodeAttribute("a0", "display")).toBe("visible");
    expect(graph.graph.getEdgeAttribute("e1", "display")).toBe("visible");
    expect(graph.graph.getNodeAttribute("a1", "display")).toBe("hidden");
  });

  it("clear() forgets expansions and searched labels", () => {
    const { graph } = estate(500, 5);
    graph.markExpanded("c0");
    graph.markSearched("a1");
    graph.clear();
    expect(graph.isExpanded("c0")).toBe(false);
  });
});
