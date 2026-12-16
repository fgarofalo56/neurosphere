import "@testing-library/jest-dom/vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import type { NodeMetrics, ViewportNode, ViewportResponse } from "../types";
import { EstateMapCanvas, type EstateSelection } from "./EstateMap";

interface Callbacks {
  onSelect(id: string | null): void;
  onActivate(id: string): void;
}
const recorder = vi.hoisted(() => ({ callbacks: [] as unknown[] }));
vi.mock("../renderer", () => ({
  createMapRenderer: vi.fn((_c: unknown, _g: unknown, callbacks: unknown) => {
    recorder.callbacks.push(callbacks);
    return {
      update: vi.fn(),
      setEdgeOffset: vi.fn(),
      select: vi.fn(),
      fit: vi.fn(),
      centreOn: vi.fn(),
      setImpact: vi.fn(),
      setReducedMotion: vi.fn(),
      kill: vi.fn(),
    };
  }),
}));
vi.mock("../../../auth/token", () => ({ getToken: vi.fn(() => Promise.resolve("t")) }));

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

const METRICS: NodeMetrics = {
  tokens: 5,
  context_size: null,
  frequency: null,
  latency_p95_ms: null,
  health: "ok",
};
function vn(id: string, kind: ViewportNode["kind"], clusterId: string | null): ViewportNode {
  return {
    id,
    kind,
    label: id,
    cluster_id: clusterId,
    member_count: kind === "cluster" ? 120 : null,
    metrics: METRICS,
  };
}
function page(nodes: ViewportNode[], over: Partial<ViewportResponse> = {}): ViewportResponse {
  return {
    domain_id: "d1",
    nodes,
    edges: [],
    truncated: false,
    truncation_reason: null,
    next_cursor: null,
    coverage: { state: "complete", lag_seconds: 0, as_of: "2026-10-20T10:00:00Z" },
    ...over,
  };
}

function Where(): null {
  const loc = useLocation();
  (globalThis as { __where?: string }).__where = loc.search;
  return null;
}

function setup(top: ViewportResponse, cluster: ViewportResponse) {
  const requested: URL[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const url = new URL(String(input));
    requested.push(url);
    const body = url.searchParams.get("cluster_id") === null ? top : cluster;
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  return { requested, client };
}

function mount(
  client: ReturnType<typeof setup>["client"],
  onSelect: (s: EstateSelection | null) => void,
  entry = "/",
) {
  return render(
    <QueryProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Where />
        <EstateMapCanvas domainId="d1" onSelect={onSelect} />
      </MemoryRouter>
    </QueryProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  recorder.callbacks.length = 0;
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("EstateMap", () => {
  it("draws a small estate in full detail and reports the selection (kept in the URL)", async () => {
    const { client } = setup(page([vn("a1", "agent", null), vn("m1", "model", null)]), page([]));
    const onSelect = vi.fn();
    mount(client, onSelect);
    const canvas = await screen.findByTestId("map-canvas");
    await waitFor(() => expect(canvas.dataset["nodeCount"]).toBe("2"));
    expect(screen.getByTestId("estate-map").dataset["detailLevel"]).toBe("full");
    const callbacks = recorder.callbacks.at(-1) as Callbacks;
    act(() => callbacks.onSelect("a1"));
    await waitFor(() =>
      expect(onSelect).toHaveBeenLastCalledWith(
        expect.objectContaining({ id: "a1", kind: "agent", expandable: false }),
      ),
    );
    expect((globalThis as { __where?: string }).__where).toContain("node=a1");
  });

  it("restores the selection from the URL", async () => {
    const { client } = setup(page([vn("a1", "agent", null)]), page([]));
    const onSelect = vi.fn();
    mount(client, onSelect, "/?node=a1");
    await waitFor(() =>
      expect(onSelect).toHaveBeenLastCalledWith(expect.objectContaining({ id: "a1" })),
    );
  });

  it("collapses clusters above 400 nodes and expands one through the cluster_id request", async () => {
    const members = Array.from({ length: 450 }, (_, i) => vn(`m${i}`, "agent", "c0"));
    const { client, requested } = setup(
      page([vn("c0", "cluster", null), ...members]),
      page([vn("m-extra", "agent", "c0")]),
    );
    const onSelect = vi.fn();
    mount(client, onSelect);
    const canvas = await screen.findByTestId("map-canvas");
    await waitFor(() => expect(canvas.dataset["nodeCount"]).toBe("451"));
    expect(screen.getByTestId("estate-map").dataset["detailLevel"]).toBe("clustered");
    const callbacks = recorder.callbacks.at(-1) as Callbacks;
    act(() => callbacks.onSelect("c0"));
    await waitFor(() =>
      expect(requested.some((u) => u.searchParams.get("cluster_id") === "c0")).toBe(true),
    );
  });

  it("shows the truncation notice at the 2000-node budget", async () => {
    const nodes = Array.from({ length: 2000 }, (_, i) => vn(`n${i}`, "agent", null));
    const { client } = setup(page(nodes, { truncated: true }), page([]));
    mount(client, vi.fn());
    expect(await screen.findByTestId("truncation-banner")).toHaveTextContent(
      "2000-node display budget",
    );
  });
});
