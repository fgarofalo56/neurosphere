import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { CompletenessTile } from "./CompletenessTile";
import { UndeclaredAgentsPage } from "./UndeclaredAgentsPage";
import type { CompletenessMetric, CompletenessResponse, UndeclaredAgentsResponse } from "./types";

// PRP-76 item 6: undeclared agents page and the explorer completeness tile.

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
const ALPHA = "commercial:e2e:catalog:agent:undeclared-alpha";
const BETA = "commercial:e2e:catalog:agent:undeclared-beta";
const UNDECLARED = "/api/v1/catalog/undeclared-agents";
const COMPLETENESS = "/api/v1/catalog/completeness";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}

function problem(status: number, code: string, reason: string): Response {
  return json({ code, reason, title: reason, status, retryable: false }, status);
}

const row = (id: string, name: string, rule: string | null, seen: string | null) => ({
  entity_id: id,
  display_name: name,
  domain_id: DOMAIN,
  discovery_rule: rule,
  first_seen: seen,
  last_seen: seen,
  etag: `etag-${name}`,
  version: 1,
});

const list = (over: Partial<UndeclaredAgentsResponse> = {}): UndeclaredAgentsResponse => ({
  items: [
    row(ALPHA, "Undeclared alpha", "foundry-agent-trace", "2026-11-29T17:30:00Z"),
    row(BETA, "Undeclared beta", null, null),
  ],
  total: 2,
  truncated: false,
  scanned: 2,
  max_scan_pages: 20,
  ...over,
});

const available = (count: number, ratio: number | null): CompletenessMetric => ({
  status: "available",
  count,
  ratio,
  basis: "basis",
  reason: null,
});

const completeness = (over: Partial<CompletenessResponse> = {}): CompletenessResponse => ({
  total: 8,
  metrics: {
    owner: available(6, 0.75),
    version_label: available(5, 0.625),
    capability_tags: available(7, 0.875),
    all_three: available(4, 0.5),
  },
  ratio: 0.5,
  truncated: false,
  scanned: 8,
  max_scan_pages: 20,
  ...over,
});

const agentEntity = {
  id: ALPHA,
  entity_type: "agent",
  domain_id: DOMAIN,
  display_name: "Undeclared alpha",
  version: 1,
  etag: "etag-Undeclared alpha",
  lifecycle_status: "draft",
  updated_at: "2026-11-30T12:00:00Z",
};

type Routes = Record<string, Response | (() => Response)>;

function mount(routes: Routes, ui: "page" | "tile") {
  const calls: URL[] = [];
  const fetchImpl: typeof fetch = (input) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    calls.push(url);
    const route = routes[url.pathname];
    if (route === undefined) return Promise.resolve(problem(404, "not_found", "unhandled"));
    return Promise.resolve(typeof route === "function" ? route() : route.clone());
  };
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter>{ui === "page" ? <UndeclaredAgentsPage /> : <CompletenessTile />}</MemoryRouter>
    </QueryProvider>,
  );
  return { calls };
}

describe("UndeclaredAgentsPage", () => {
  it("lists undeclared agents with domain, rule, first and last seen", async () => {
    mount({ [UNDECLARED]: json(list()) }, "page");
    const rows = await screen.findAllByTestId("undeclared-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("Undeclared alpha")).toBeTruthy();
    expect(within(rows[0]!).getByText("foundry-agent-trace")).toBeTruthy();
    expect(within(rows[0]!).getByText(DOMAIN)).toBeTruthy();
    expect(within(rows[1]!).getByText("(not recorded)")).toBeTruthy();
    expect(within(rows[1]!).getAllByText("(none recorded)")).toHaveLength(2);
    expect(screen.getByTestId("undeclared-count")).toHaveTextContent("2 undeclared agents listed");
    expect(screen.queryByTestId("undeclared-truncated")).toBeNull();
  });

  it("says undeclared means unregistered and never calls an agent unsafe or the estate complete", async () => {
    mount({ [UNDECLARED]: json(list()) }, "page");
    await screen.findAllByTestId("undeclared-row");
    const text = (document.body.textContent ?? "").toLowerCase();
    expect(screen.getByTestId("undeclared-note")).toHaveTextContent("not unsafe");
    expect(text).not.toContain("malicious");
    expect(text).not.toContain("rogue");
    expect(text).not.toContain("estate is complete");
  });

  it("shows an empty state when nothing is undeclared", async () => {
    mount({ [UNDECLARED]: json(list({ items: [], total: 0, scanned: 0 })) }, "page");
    expect(await screen.findByTestId("empty-state")).toBeTruthy();
    expect(screen.queryByTestId("undeclared-row")).toBeNull();
  });

  it("shows the scan bound when the result is truncated", async () => {
    mount({ [UNDECLARED]: json(list({ truncated: true, max_scan_pages: 7 })) }, "page");
    expect(await screen.findByTestId("undeclared-truncated")).toHaveTextContent("bound of 7 pages");
    expect(screen.getByTestId("undeclared-truncated")).toHaveTextContent("Partial result");
  });

  it("opens the existing edit form prefilled for the draft when Register is pressed", async () => {
    const user = userEvent.setup();
    const { calls } = mount(
      {
        [UNDECLARED]: json(list()),
        [`/api/v1/catalog/entities/${encodeURIComponent(ALPHA)}`]: json(agentEntity),
      },
      "page",
    );
    const rows = await screen.findAllByTestId("undeclared-row");
    await user.click(within(rows[0]!).getByRole("button", { name: /register undeclared alpha/i }));
    const form = await screen.findByTestId("entity-form");
    expect(within(form).getByText("Edit entity")).toBeTruthy();
    expect(within(form).getByDisplayValue("Undeclared alpha")).toBeTruthy();
    expect(calls.some((c) => c.pathname.endsWith(encodeURIComponent(ALPHA)))).toBe(true);
  });

  it("renders an error state with retry", async () => {
    mount({ [UNDECLARED]: problem(500, "internal", "boom") }, "page");
    expect(await screen.findByTestId("query-error")).toBeTruthy();
  });

  it("renders the forbidden state on 403", async () => {
    mount({ [UNDECLARED]: problem(403, "forbidden", "scope_mismatch") }, "page");
    expect(await screen.findByTestId("forbidden-state")).toBeTruthy();
  });
});

describe("CompletenessTile", () => {
  it("shows owner, version, tags and all-three percentages", async () => {
    mount({ [COMPLETENESS]: json(completeness()) }, "tile");
    expect(await screen.findByTestId("completeness-owner-ratio")).toHaveTextContent("75%");
    expect(screen.getByTestId("completeness-version_label-ratio")).toHaveTextContent("63%");
    expect(screen.getByTestId("completeness-capability_tags-ratio")).toHaveTextContent("88%");
    expect(screen.getByTestId("completeness-all_three-ratio")).toHaveTextContent("50%");
    expect(screen.getByTestId("completeness-total")).toHaveTextContent("8 registered agents");
    expect(screen.queryByTestId("completeness-truncated")).toBeNull();
  });

  it("says the numbers are not quality or compliance", async () => {
    mount({ [COMPLETENESS]: json(completeness()) }, "tile");
    await screen.findByTestId("completeness-owner-ratio");
    expect(screen.getByTestId("completeness-note")).toHaveTextContent(
      "nothing about quality or compliance",
    );
  });

  it("shows not enough data for a null ratio, never 0 or 100", async () => {
    const empty = { ...available(0, null) };
    mount(
      {
        [COMPLETENESS]: json(
          completeness({
            total: 0,
            scanned: 0,
            ratio: null,
            metrics: {
              owner: empty,
              version_label: empty,
              capability_tags: empty,
              all_three: empty,
            },
          }),
        ),
      },
      "tile",
    );
    const owner = await screen.findByTestId("completeness-owner-ratio");
    expect(owner).toHaveTextContent("not enough data");
    expect(screen.getByTestId("completeness-all_three-ratio")).toHaveTextContent("not enough data");
    expect(owner.textContent).not.toMatch(/%/);
  });

  it("shows the reason of an unavailable metric in plain words", async () => {
    const unavailable: CompletenessMetric = {
      status: "unavailable",
      count: null,
      ratio: null,
      basis: "basis",
      reason: "agent_capabilities_field_absent",
    };
    mount(
      {
        [COMPLETENESS]: json(
          completeness({
            ratio: null,
            metrics: {
              owner: available(6, 0.75),
              version_label: available(5, 0.625),
              capability_tags: unavailable,
              all_three: unavailable,
            },
          }),
        ),
      },
      "tile",
    );
    const tags = await screen.findByTestId("completeness-capability_tags-unavailable");
    expect(tags).toHaveTextContent("Not available");
    expect(tags).toHaveTextContent("no capabilities field");
    expect(tags.textContent).not.toContain("agent_capabilities_field_absent");
    expect(screen.getByTestId("completeness-owner-ratio")).toHaveTextContent("75%");
  });

  it("shows the scan bound and a partial-result note when truncated", async () => {
    mount({ [COMPLETENESS]: json(completeness({ truncated: true, max_scan_pages: 5 })) }, "tile");
    const note = await screen.findByTestId("completeness-truncated");
    expect(note).toHaveTextContent("bound of 5 pages");
    expect(note).toHaveTextContent("Partial result");
  });

  it("renders an error state", async () => {
    mount({ [COMPLETENESS]: problem(500, "internal", "boom") }, "tile");
    expect(await screen.findByTestId("query-error")).toBeTruthy();
  });

  it("links to the undeclared page", async () => {
    mount({ [COMPLETENESS]: json(completeness()) }, "tile");
    const link = await screen.findByTestId("completeness-undeclared-link");
    expect(link.getAttribute("href")).toBe("/catalog/undeclared");
  });
});
