import type { IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { createStubMsalInstance } from "../../../tests/e2e-support/stubMsal";
import { MeasurementBlockCard } from "./MeasurementBlockCard";
import { ProductMetricsPage } from "./ProductMetricsPage";
import { METRICS_STRINGS as S } from "./strings";
import * as strings from "./strings";
import type { MeasurementBlock } from "./types";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const API = "http://api.test";
const DOMAIN = "commercial:test:catalog:domain:finance";

function block(over: Partial<MeasurementBlock> = {}): MeasurementBlock {
  return {
    key: "recommendation_acceptance",
    label: "Recommendation acceptance rate",
    status: "measured",
    reason: null,
    numerator: 3,
    denominator: 4,
    value: 0.75,
    window_start: "2026-11-21T09:00:00Z",
    window_end: "2026-12-21T09:00:00Z",
    source: "recommendations.match_metrics",
    basis: "Accepted divided by accepted plus rejected.",
    target: "Target (original PRD): more than 60 percent",
    data_origin: "synthetic",
    weeks: [],
    parts: [],
    partial: false,
    comparison: null,
    ...over,
  };
}

const json = (b: unknown, status = 200): Response =>
  new Response(JSON.stringify(b), {
    status,
    headers: { "content-type": status < 300 ? "application/json" : "application/problem+json" },
  });

function renderNode(node: React.ReactElement, fetchImpl: typeof fetch, url = "/"): void {
  const instance = createStubMsalInstance() as unknown as IPublicClientApplication;
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("token"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <MsalProvider instance={instance}>
      <QueryProvider client={client}>
        <MemoryRouter initialEntries={[url]}>{node}</MemoryRouter>
      </QueryProvider>
    </MsalProvider>,
  );
}

describe("metrics strings", () => {
  it("keep the page intro to one sentence and never grade a number", () => {
    expect(S.pageSummary.match(/[.!?](?=\s+[A-Z])/g) ?? []).toHaveLength(0);
    expect(S.pageSummary.length).toBeLessThanOrEqual(160);
    const text = JSON.stringify(strings);
    expect(text).not.toMatch(
      /\b(healthy|on track|passed|failed|achieved|met the goal|good|poor)\b/i,
    );
  });
});

describe("MeasurementBlockCard", () => {
  it("shows numerator, denominator, window, source, target and how it is measured", () => {
    renderNode(<MeasurementBlockCard block={block()} />, vi.fn() as unknown as typeof fetch);
    expect(screen.getByTestId("block-numerator").textContent).toBe("3");
    expect(screen.getByTestId("block-denominator").textContent).toBe("4");
    expect(screen.getByTestId("block-value").textContent).toBe("75%");
    expect(screen.getByTestId("block-target").textContent).toContain("Target (original PRD)");
    expect(screen.getByTestId("block-origin").textContent).toBe(S.origin.synthetic);
    expect(screen.getByTestId("block-basis").textContent).toContain(S.howMeasured);
    expect(screen.getByText("recommendations.match_metrics")).toBeTruthy();
  });

  it("shows no value, not zero, when there is no denominator", () => {
    renderNode(
      <MeasurementBlockCard block={block({ numerator: 0, denominator: 0, value: null })} />,
      vi.fn() as unknown as typeof fetch,
    );
    expect(screen.getByTestId("block-value").textContent).toBe(S.noValue);
  });

  it("shows the reason of an unavailable block and withholds small groups", () => {
    renderNode(
      <MeasurementBlockCard
        block={block({
          key: "copilot_weekly_active_users",
          label: "Copilot weekly active users",
          status: "insufficient_data",
          reason: "group_below_minimum",
          numerator: null,
          denominator: null,
          value: null,
          weeks: [
            {
              week: "2026-W50",
              window_start: "2026-12-14T00:00:00Z",
              window_end: "2026-12-21T00:00:00Z",
              active_users: null,
              sample_count: null,
              median_ms: null,
              p95_ms: null,
              outcomes: null,
              suppressed: true,
            },
          ],
        })}
      />,
      vi.fn() as unknown as typeof fetch,
    );
    expect(screen.getByTestId("block-status").textContent).toContain("group_below_minimum");
    expect(screen.getByTestId("week-row").textContent).toContain(S.weeks.suppressed);
  });

  it("prints the not-measurable comparison with its reason", () => {
    renderNode(
      <MeasurementBlockCard
        block={block({
          key: "copilot_answer_time",
          comparison: {
            status: "not_measurable",
            reason: "no_baseline",
            text: "No manual-search time was measured.",
          },
        })}
      />,
      vi.fn() as unknown as typeof fetch,
    );
    expect(screen.getByTestId("block-comparison").textContent).toContain("no_baseline");
  });
});

describe("ProductMetricsPage", () => {
  const domainBody = {
    domain_id: DOMAIN,
    generated_at: "2026-12-21T09:00:00Z",
    blocks: [
      block(),
      block({ key: "agent_metadata_completeness", label: "Agent metadata completeness" }),
    ],
  };

  it("shows the domain blocks and says customer usage needs an administrator", async () => {
    const fetchImpl = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/metrics/product/domains/"))
        return Promise.resolve(json(domainBody));
      return Promise.resolve(json({}));
    }) as unknown as typeof fetch;
    renderNode(
      <ProductMetricsPage />,
      fetchImpl,
      `/metrics/product?domain_id=${encodeURIComponent(DOMAIN)}`,
    );
    expect(await screen.findByTestId("block-recommendation_acceptance")).toBeTruthy();
    expect(screen.getByTestId("block-agent_metadata_completeness")).toBeTruthy();
    expect(screen.getByTestId("customer-needs-admin")).toBeTruthy();
    const customerCalls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls.filter(
      (c) => String(c[0]).includes("/metrics/product/customer"),
    );
    expect(customerCalls).toHaveLength(0); // a caller without config.manage never asks
  });

  it("asks for a domain first", () => {
    renderNode(
      <ProductMetricsPage />,
      vi.fn(() => Promise.resolve(json({}))) as unknown as typeof fetch,
      "/metrics/product",
    );
    expect(screen.getByTestId("domain-required")).toBeTruthy();
  });
});
