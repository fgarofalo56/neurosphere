import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import type { CatalogEntityView } from "../explorerTypes";
import { HistoryTab, buildRows } from "./HistoryTab";
import type { RevisionItem } from "./hooks";

// PRP-76 item 5: History tab (revision list, reconstructed badge, gaps, diff, current scopes).

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const API = "http://api.test";
const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const AGENT = "commercial:e2e:catalog:agent:history-agent";
const LEDGER = "commercial:e2e:catalog:grounding_source:ledger-store";
const VERSIONS = "/api/v1/catalog/versions";
const DIFF = "/api/v1/catalog/versions/diff";
const NEIGHBORS = "/api/v1/catalog/lineage/neighbors";

const entity = {
  id: AGENT,
  entity_type: "agent",
  domain_id: DOMAIN,
  version: 4,
  etag: "etag-4",
  lifecycle_status: "active",
  updated_at: "2026-11-30T12:00:00Z",
  display_name: "History agent",
} as unknown as CatalogEntityView;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}

function problem(status: number, code: string, reason: string): Response {
  return json({ code, reason, title: reason, status, retryable: false }, status);
}

const record = (version: number, operation = "update", fields: string[] = ["capabilities"]) => ({
  revision_id: `${AGENT}@${String(version)}`,
  entity_id: AGENT,
  entity_type: "agent",
  entity_version: version,
  previous_version: version === 1 ? null : version - 1,
  operation,
  recorded_at: "2026-11-30T12:00:00Z",
  recorded_by: version === 1 ? null : "pseudo-steward-2",
  changed_fields: fields,
  change_reason: null,
});
const item = (version: number, reconstructed = false) => ({
  revision: record(version, version === 1 ? "create" : "update"),
  reconstructed,
});

const graph = (withScope: boolean) => ({
  nodes: withScope
    ? [
        {
          id: LEDGER,
          entity_type: "grounding_source",
          domain_id: DOMAIN,
          display_name: "Ledger store",
          version: 1,
          etag: "e",
          lifecycle_status: "active",
          updated_at: "2026-11-30T12:00:00Z",
        },
      ]
    : [],
  edges: withScope
    ? [
        {
          edge_id: "edge-reads-1",
          relation_type: "reads",
          source_id: AGENT,
          target_id: LEDGER,
          domain_id: DOMAIN,
          status: "asserted",
          confidence: 1,
        },
      ]
    : [],
  paths: [],
  truncated: false,
  truncated_reason: null,
});

type Handler = (url: URL) => Response;

function mount(routes: Record<string, Handler | Response>) {
  const calls: URL[] = [];
  const fetchImpl: typeof fetch = (input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    calls.push(url);
    const route = routes[url.pathname];
    if (route === undefined) return Promise.reject(new Error(`unhandled: ${url.pathname}`));
    return Promise.resolve(typeof route === "function" ? route(url) : route.clone());
  };
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter>
        <HistoryTab entity={entity} />
      </MemoryRouter>
    </QueryProvider>,
  );
  return { calls };
}

describe("buildRows", () => {
  it("interleaves gap markers by version, newest first", () => {
    const items = [item(4), item(2), item(1)] as unknown as RevisionItem[];
    expect(buildRows(items, [3, 3]).map((r) => `${r.kind}:${String(r.version)}`)).toEqual([
      "revision:4",
      "gap:3",
      "revision:2",
      "revision:1",
    ]);
  });
});

describe("History tab", () => {
  it("lists revisions newest first with a visible gap marker and pages with the cursor", async () => {
    const user = userEvent.setup();
    const { calls } = mount({
      [VERSIONS]: (url) =>
        url.searchParams.get("cursor") === null
          ? json({ items: [item(4), item(2)], next_cursor: "v2", gaps: [3] })
          : json({ items: [item(1)], next_cursor: null, gaps: [] }),
      [NEIGHBORS]: json(graph(false)),
    });
    expect(await screen.findAllByTestId("history-row")).toHaveLength(2);
    const order = screen
      .getAllByTestId(/^history-(row|gap)$/)
      .map((r) => r.getAttribute("data-version"));
    expect(order).toEqual(["4", "3", "2"]);
    expect(screen.getByTestId("history-gap-note")).toHaveTextContent(
      "Version 3: no stored revision",
    );
    expect(calls.find((u) => u.pathname === VERSIONS)?.searchParams.get("entity_id")).toBe(AGENT);

    await user.click(screen.getByTestId("history-load-more"));
    await waitFor(() => expect(screen.getAllByTestId("history-row")).toHaveLength(3));
    expect(calls.some((u) => u.searchParams.get("cursor") === "v2")).toBe(true);
    expect(screen.queryByTestId("history-load-more")).toBeNull();
  });

  it("badges a reconstructed revision and explains it", async () => {
    mount({
      [VERSIONS]: json({ items: [item(1, true)], next_cursor: null, gaps: [] }),
      [NEIGHBORS]: json(graph(false)),
    });
    expect(await screen.findByTestId("history-reconstructed")).toHaveTextContent("Reconstructed");
    expect(screen.getByTestId("history-reconstructed-note")).toHaveTextContent(
      "no earlier version is invented",
    );
  });

  it("shows added and removed capabilities and tags, and the current scopes beside the diff", async () => {
    const user = userEvent.setup();
    const { calls } = mount({
      [VERSIONS]: json({ items: [item(4), item(2), item(1)], next_cursor: null, gaps: [3] }),
      [NEIGHBORS]: json(graph(true)),
      [DIFF]: json({
        schema_version: "1.0.0",
        entity_id: AGENT,
        entity_type: "agent",
        from_version: 1,
        to_version: 2,
        changes: [{ path: "/environment", op: "changed", before: "unknown", after: "production" }],
        capability_changes: { added: ["ledger.query"], removed: ["document.summarize"] },
        tag_changes: { added: ["beta"], removed: [] },
        truncated: false,
      }),
    });
    await screen.findAllByTestId("history-row");
    expect(screen.getByTestId("revision-diff-pick")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: /From version/ }));
    await user.click(await screen.findByRole("option", { name: "1" }));
    await user.click(screen.getByRole("combobox", { name: /To version/ }));
    await user.click(await screen.findByRole("option", { name: "2" }));

    const diff = await screen.findByTestId("revision-diff");
    expect(within(diff).getByTestId("capabilities-added")).toHaveTextContent("ledger.query");
    expect(within(diff).getByTestId("capabilities-removed")).toHaveTextContent(
      "document.summarize",
    );
    expect(within(diff).getByTestId("tags-added")).toHaveTextContent("beta");
    expect(within(diff).getByTestId("tags-removed-none")).toBeInTheDocument();
    expect(within(diff).getByTestId("revision-diff-row")).toHaveTextContent("/environment");
    const request = calls.find((u) => u.pathname === DIFF);
    expect(request?.searchParams.get("from")).toBe("1");
    expect(request?.searchParams.get("to")).toBe("2");

    expect(await screen.findByTestId("declared-scope")).toHaveTextContent("Reads: Ledger store");
    expect(screen.getByTestId("declared-scopes-note")).toHaveTextContent(
      "not part of version diffs",
    );
  });

  it("asks for a lower first version instead of calling the diff route", async () => {
    const user = userEvent.setup();
    const { calls } = mount({
      [VERSIONS]: json({ items: [item(2), item(1)], next_cursor: null, gaps: [] }),
      [NEIGHBORS]: json(graph(false)),
    });
    await screen.findAllByTestId("history-row");
    await user.click(screen.getByRole("combobox", { name: /From version/ }));
    await user.click(await screen.findByRole("option", { name: "2" }));
    await user.click(screen.getByRole("combobox", { name: /To version/ }));
    await user.click(await screen.findByRole("option", { name: "1" }));
    expect(await screen.findByTestId("revision-diff-range")).toBeInTheDocument();
    expect(calls.some((u) => u.pathname === DIFF)).toBe(false);
  });

  it("renders an unavailable state, not an error, for 503 revisions_unconfigured", async () => {
    mount({
      [VERSIONS]: problem(503, "dependency_transient", "revisions_unconfigured"),
      [NEIGHBORS]: json(graph(false)),
    });
    const state = await screen.findByTestId("history-unavailable");
    expect(state).toHaveTextContent("History is not enabled");
    expect(within(state).getByRole("link", { name: "Open system settings" })).toHaveAttribute(
      "href",
      "/admin/system",
    );
    expect(screen.queryByTestId("history-error")).toBeNull();
    expect(screen.queryByTestId("history-load-more")).toBeNull();
  });

  it("shows a retryable error for any other failure", async () => {
    mount({
      [VERSIONS]: problem(500, "dependency_transient", "store_failed"),
      [NEIGHBORS]: json(graph(false)),
    });
    expect(await screen.findByTestId("history-error")).toBeInTheDocument();
    expect(screen.queryByTestId("history-unavailable")).toBeNull();
  });
});
