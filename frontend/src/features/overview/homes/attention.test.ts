import { useQuery } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient, useApiClient } from "../../../api/index.js";
import { SOURCE_STATUS_KEY } from "../../source-status/hooks";
import { SOURCE_STATUS_PATH } from "../../source-status/strings";
import { buildAttention, useAttentionItems, type AttentionReads } from "./attention";

const DOMAIN = ["commercial", "t", "sandbox", "domain", "finance"].join(":");
const Q = `?domain_id=${encodeURIComponent(DOMAIN)}`;

const ok = <T>(data: T) => ({ status: "success" as const, data });
const pending = { status: "pending" as const };
const failed = { status: "error" as const };

function reads(overrides: Partial<AttentionReads> = {}): AttentionReads {
  return {
    review: ok({ items: [] }),
    awaitingApproval: ok({ items: [] }),
    awaitingConfirmation: ok({ items: [] }),
    sources: ok({ sources: [] }),
    ...overrides,
  };
}

describe("buildAttention", () => {
  it("lists one linked item per non-empty read, decisions first, with one action each", () => {
    const result = buildAttention(
      reads({
        review: ok({ items: [{}, {}], next_cursor: "more" }),
        awaitingApproval: ok({ items: [{}] }),
        awaitingConfirmation: ok({ items: [{}, {}, {}] }),
        sources: ok({
          sources: [
            { source: "billing", state: "failing", last_success_at: null, available: true },
            { source: "foundry", state: "connected", last_success_at: null, available: true },
          ],
        }),
      }),
      DOMAIN,
    );
    expect(result.items.map((i) => [i.kind, i.title, i.action.to])).toEqual([
      ["review", "2+ items wait for review", `/review${Q}`],
      ["awaiting_approval", "1 action waits for approval", `/actions${Q}`],
      ["awaiting_confirmation", "3 actions wait for confirmation", `/actions${Q}`],
      ["source_failing", "Cost and billing is failing", "/admin/sources/connectors"],
    ]);
    for (const item of result.items) expect(item.action.label.length).toBeGreaterThan(3);
    expect(result).toMatchObject({ loading: false, unavailable: 0, reads: 4 });
  });

  it("leaves out a forbidden or failed read, never as zero, and counts it", () => {
    const result = buildAttention(
      reads({ review: failed, sources: failed, awaitingApproval: ok({ items: [{}] }) }),
      DOMAIN,
    );
    expect(result.items.map((i) => i.kind)).toEqual(["awaiting_approval"]);
    expect(result.unavailable).toBe(2);
    expect(result.items.some((i) => i.title.startsWith("0"))).toBe(false);
  });

  it("reports loading and invents nothing while a read is pending", () => {
    const result = buildAttention(
      {
        review: pending,
        awaitingApproval: pending,
        awaitingConfirmation: pending,
        sources: pending,
      },
      DOMAIN,
    );
    expect(result).toEqual({ items: [], loading: true, unavailable: 0, reads: 4 });
  });

  it("tolerates a source body without a list", () => {
    expect(buildAttention(reads({ sources: ok({}) }), DOMAIN).items).toEqual([]);
  });
});

describe("useAttentionItems", () => {
  function setup(answer: (path: string) => Response) {
    const fetchImpl = vi.fn<typeof fetch>((input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      return Promise.resolve(answer(new URL(url).pathname));
    });
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("test-credential"),
      fetchImpl,
      maxRetries: 0,
    });
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryProvider, { client, children });
    return { fetchImpl, wrapper };
  }

  function json(status: number, body: unknown): Response {
    return new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
    });
  }

  it("composes only existing reads and counts a forbidden one", async () => {
    const { fetchImpl, wrapper } = setup((path) => {
      if (path.endsWith("/items")) return json(403, { status: 403, code: "forbidden" });
      if (path === "/api/v1/sources/status") return json(200, { sources: [] });
      return json(200, { items: [{ intent: { id: "a" } }] });
    });
    const { result } = renderHook(() => useAttentionItems(DOMAIN), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.unavailable).toBe(1);
    expect(result.current.items.map((i) => i.kind)).toEqual([
      "awaiting_approval",
      "awaiting_confirmation",
    ]);
    const paths = fetchImpl.mock.calls.map(([input]) => new URL(String(input)).pathname).sort();
    const enc = encodeURIComponent(DOMAIN);
    expect(paths).toEqual(
      [
        `/api/v1/actions/domains/${enc}/intents`,
        `/api/v1/actions/domains/${enc}/intents`,
        `/api/v1/review/domains/${enc}/items`,
        "/api/v1/sources/status",
      ].sort(),
    );
  });

  it("keeps a failed read unavailable (not pending) when a second observer refetches it", async () => {
    let sourceCalls = 0;
    const fetchImpl = vi.fn<typeof fetch>((input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (new URL(url).pathname === "/api/v1/sources/status") {
        sourceCalls += 1;
        // The refetch stays in flight, which is when TanStack Query reports "pending".
        if (sourceCalls > 1) return new Promise<Response>(() => undefined);
      }
      return Promise.resolve(json(403, { status: 403, code: "forbidden" }));
    });
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("test-credential"),
      fetchImpl,
      maxRetries: 0,
    });
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryProvider, { client, children });
    const { result, rerender } = renderHook(
      ({ second }: { second: boolean }) => {
        const api = useApiClient();
        // The second observer of the shared source status read (as a home's own read is).
        useQuery({
          queryKey: [SOURCE_STATUS_KEY],
          queryFn: ({ signal }) => api.get(SOURCE_STATUS_PATH, undefined, signal),
          staleTime: 60_000,
          enabled: second,
        });
        return useAttentionItems(DOMAIN);
      },
      { wrapper, initialProps: { second: false } },
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.unavailable).toBe(4);

    rerender({ second: true });
    await waitFor(() => expect(sourceCalls).toBe(2));
    expect(result.current.loading).toBe(false);
    expect(result.current.unavailable).toBe(4);
  });

  it("makes no domain request until the domain is known", async () => {
    const { fetchImpl, wrapper } = setup(() => json(200, { sources: [] }));
    const { result } = renderHook(() => useAttentionItems(""), { wrapper });
    await waitFor(() => expect(fetchImpl).toHaveBeenCalledTimes(1));
    expect(new URL(String(fetchImpl.mock.calls[0]?.[0])).pathname).toBe("/api/v1/sources/status");
    expect(result.current.loading).toBe(true);
  });
});
