import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../../api";
import { EnforcementBindingsPage } from "../EnforcementBindingsPage";
import { TOOL_STRINGS } from "./strings";

// SYNTHETIC fixtures only.

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const D = encodeURIComponent(DOMAIN);
const TOOLS = `/api/v1/governance/enforcement/tools/domains/${D}/bindings`;
const PAGE = `/governance/enforcement?domain_id=${D}`;
const STATEMENT = "blocks NeuroSphere's own tool calls only";

function row(point: string, n: number, over: Record<string, unknown> = {}) {
  return {
    binding: {
      schema_version: "1.0.0",
      binding_id: `b-${String(n).repeat(32)}`,
      cloud: "commercial",
      customer_id: "e2e",
      domain_id: DOMAIN,
      policy_id: "fin-pii",
      policy_version: 1,
      point,
      mode: "audit",
      state: "pending",
      target: null,
      last_verified_at: null,
      ...over,
    },
    etag: `"etag-${n}"`,
    version: 1,
    retired: false,
    capability: {
      point,
      can_block: true,
      what_it_blocks: "NeuroSphere's own copilot tool calls.",
      owning_prp: "PRP-113",
    },
    statement: STATEMENT,
    last_24h: { allow: 4, audit: 2, deny: n === 1 ? 1 : 0 },
  };
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function setup(tools: Response) {
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const url = new URL(String(input));
    if (url.pathname === TOOLS) return Promise.resolve(tools.clone());
    return Promise.resolve(json({ items: [] }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    [{ path: "/governance/enforcement", element: <EnforcementBindingsPage /> }],
    { initialEntries: [PAGE] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return { fetchImpl };
}

describe("PRP-113 item 6: tool and MCP binding rows", () => {
  it("shows the three points with mode, target, counts and the capability statement", async () => {
    const { fetchImpl } = setup(
      json({
        guard_state: "active",
        statement: STATEMENT,
        items: [
          row("mcp_client", 3, {
            target: {
              canonical_id: "commercial:e2e:neurosphere:mcp_server:mcp-x",
              entity_type: "mcp_server",
            },
          }),
          row("tool_call", 1, { mode: "enforce" }),
          row("mcp_server", 2),
        ],
      }),
    );
    const rows = await screen.findAllByTestId("tool-binding-row");
    expect(rows.map((r) => r.getAttribute("data-point"))).toEqual([
      "tool_call",
      "mcp_server",
      "mcp_client",
    ]);
    const [copilot, server, client] = rows;
    expect(copilot).toHaveTextContent(TOOL_STRINGS.points.tool_call ?? "");
    expect(copilot).toHaveTextContent("Enforce");
    expect(copilot).toHaveTextContent(TOOL_STRINGS.targetAll);
    expect(within(copilot as HTMLElement).getByTestId("tool-binding-counts")).toHaveTextContent(
      "1 denied, 2 would deny, 4 allowed",
    );
    expect(server).toHaveTextContent("Audit");
    expect(client).toHaveTextContent("commercial:e2e:neurosphere:mcp_server:mcp-x");
    expect(screen.getByTestId("tool-capability-statement")).toHaveTextContent(
      "Blocks NeuroSphere's own tool calls only",
    );
    const asked = fetchImpl.mock.calls.map((c) => new URL(String(c[0])).pathname);
    expect(asked).toContain(TOOLS);
  });

  it("says so when the guard is switched off and when there are no rows", async () => {
    setup(json({ guard_state: "disabled", statement: STATEMENT, items: [] }));
    await screen.findByTestId("tool-guard-disabled");
    expect(screen.getByTestId("tool-bindings-empty")).toHaveTextContent(TOOL_STRINGS.empty);
    expect(screen.queryByTestId("tool-binding-row")).toBeNull();
  });

  it("a refused read shows the load error, the gateway list still renders", async () => {
    setup(
      new Response(
        JSON.stringify({
          type: "about:blank",
          title: "forbidden",
          status: 403,
          code: "forbidden",
          reason: "forbidden",
          retryable: false,
          correlation_id: "corr-test",
        }),
        { status: 403, headers: { "content-type": "application/problem+json" } },
      ),
    );
    const panel = await screen.findByTestId("tool-bindings");
    await within(panel).findByTestId("forbidden-state");
    expect(screen.queryByTestId("tool-binding-row")).toBeNull();
    expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
  });
});
