import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api";
import { POINT_CAPABILITIES } from "../policy/capabilities";
import { EnforcementBindingsPage } from "./EnforcementBindingsPage";
import { STRINGS } from "./strings";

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
const ROOT = `/api/v1/governance/enforcement/gateway/domains/${D}/bindings`;
const PAGE = `/governance/enforcement?domain_id=${D}`;
const BID = `b-${"1".repeat(32)}`;
const GW = `gw-${"e".repeat(32)}`;
const INTENT = "00000000-0000-4000-8000-0000000000aa";

function bindingView(over: Record<string, unknown> = {}, binding: Record<string, unknown> = {}) {
  return {
    binding: {
      schema_version: "1.0.0",
      binding_id: BID,
      cloud: "commercial",
      customer_id: "e2e",
      domain_id: DOMAIN,
      policy_id: "fin-models",
      policy_version: 1,
      point: "gateway",
      mode: "enforce",
      state: "pending",
      target: null,
      last_verified_at: null,
      ...binding,
    },
    etag: '"etag-1"',
    version: 1,
    retired: false,
    capability: {
      point: "gateway",
      can_block: true,
      what_it_blocks: POINT_CAPABILITIES.gateway.what_it_blocks,
      owning_prp: "PRP-112",
    },
    gateway_id: null,
    gateways: [{ gateway_id: GW, name: "apim-throwaway", cloud: "commercial", mode: "manage" }],
    advisory: null,
    note: "Verified on the in-memory gateway twin only; the live gateway check (G17) is open.",
    ...over,
  };
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function problem(status: number, reason: string): Response {
  return new Response(
    JSON.stringify({
      type: "about:blank",
      title: "refused",
      status,
      code: status === 403 ? "forbidden" : "conflict",
      reason,
      retryable: false,
      correlation_id: "corr-test",
    }),
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

interface Post {
  readonly path: string;
  readonly body: Record<string, unknown>;
}

function setup(items: unknown[], onPost: (post: Post) => Response = () => json({})) {
  const posts: Post[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input));
    if ((init?.method ?? "GET") === "POST") {
      const post = {
        path: url.pathname,
        body: JSON.parse(String(init?.body)) as Record<string, unknown>,
      };
      posts.push(post);
      return Promise.resolve(onPost(post));
    }
    if (url.pathname === ROOT) return Promise.resolve(json({ items }));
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
  return { fetchImpl, posts };
}

describe("PRP-112 item 6: enforcement bindings page", () => {
  it("lists gateway bindings with what the point can block and the twin-only note", async () => {
    const { fetchImpl } = setup([bindingView()]);
    const panel = await screen.findByTestId("enforcement-binding");
    expect(within(panel).getByTestId("binding-capability")).toHaveTextContent(
      POINT_CAPABILITIES.gateway.what_it_blocks,
    );
    expect(within(panel).getByTestId("binding-note")).toHaveTextContent("G17");
    const url = new URL(String(fetchImpl.mock.calls[0]?.[0]));
    expect(url.pathname).toBe(ROOT);
    expect(url.searchParams.get("point")).toBe("gateway");
  });

  it("an audit binding offers no apply", async () => {
    setup([bindingView({}, { mode: "audit" })]);
    await screen.findByTestId("binding-not-enforce");
    expect(screen.getByTestId("apply-canary")).toBeDisabled();
    expect(screen.getByTestId("apply-all")).toBeDisabled();
  });

  it("shows the Government and observe advisories and disables writes", async () => {
    const message = "Government: audit only, the gateway cannot be managed in this cloud";
    setup([bindingView({ advisory: message })]);
    expect(await screen.findByTestId("binding-advisory")).toHaveTextContent(message);
    expect(screen.getByTestId("apply-canary")).toBeDisabled();
    expect(screen.getByTestId("remove")).toBeDisabled();
    expect(screen.getByTestId("check")).toBeDisabled();
    cleanup();
    setup([bindingView({ advisory: "gateway in observe mode" })]);
    expect(await screen.findByTestId("binding-advisory")).toHaveTextContent("observe mode");
  });

  it("drafts a canary apply after confirmation, then records the result", async () => {
    const user = userEvent.setup();
    const { posts } = setup([bindingView()], (post) => {
      if (post.path.endsWith("/apply")) {
        return json(
          {
            intent: { intent_id: INTENT, state: "validated" },
            advisory: false,
            requires_approval: true,
            self_approval_forbidden: true,
            review_item_id: null,
            execution: null,
          },
          201,
        );
      }
      if (post.path.endsWith("/record")) {
        return json(bindingView({}, { state: "applied" }));
      }
      return json({});
    });
    await user.click(await screen.findByTestId("apply-canary"));
    const dialog = await screen.findByTestId("change-confirm-dialog");
    expect(within(dialog).getByTestId("change-target")).toHaveTextContent(BID);
    expect(within(dialog).getByTestId("change-target")).toHaveTextContent(GW);
    expect(within(dialog).getByTestId("change-version")).toHaveTextContent('"etag-1"');
    expect(within(dialog).getAllByTestId("change-diff-row")[0]).toHaveTextContent("canary");
    await user.type(
      within(dialog).getByRole("textbox", { hidden: true }),
      "turn on the allow-list",
    );
    await user.click(within(dialog).getByRole("button", { name: /confirm/i, hidden: true }));
    expect(await screen.findByTestId("binding-drafted")).toHaveTextContent(STRINGS.drafted);
    expect(posts[0]?.path).toBe(`${ROOT}/${BID}/apply`);
    expect(posts[0]?.body).toMatchObject({ rollout: "canary", gateway_id: GW, channel: "button" });
    await user.click(screen.getByTestId("record"));
    await waitFor(() =>
      expect(screen.getByTestId("binding-drafted")).toHaveTextContent(STRINGS.recorded),
    );
    expect(posts[1]).toEqual({ path: `${ROOT}/${BID}/record`, body: { intent_id: INTENT } });
  });

  it("shows a refusal reason in words", async () => {
    const user = userEvent.setup();
    setup([bindingView()], () => problem(409, "resource_not_owned"));
    await user.click(await screen.findByTestId("apply-all"));
    const dialog = await screen.findByTestId("change-confirm-dialog");
    await user.type(within(dialog).getByRole("textbox", { hidden: true }), "roll out");
    await user.click(within(dialog).getByRole("button", { name: /confirm/i, hidden: true }));
    const refusal = await screen.findByTestId("binding-refusal");
    expect(refusal).toHaveTextContent(STRINGS.reasons.resource_not_owned ?? "");
    expect(screen.getByTestId("binding-refusal-reason")).toHaveTextContent("resource_not_owned");
  });

  it("check reports drift", async () => {
    const user = userEvent.setup();
    setup([bindingView()], () =>
      json({ binding: bindingView(), drifted: true, reason: "governance_fragment_missing" }),
    );
    await user.click(await screen.findByTestId("check"));
    const result = await screen.findByTestId("binding-check");
    expect(result).toHaveAttribute("data-drifted", "true");
    expect(result).toHaveTextContent(STRINGS.checkDrifted);
  });

  it("shows the no-access state on 403", async () => {
    setup([]);
    cleanup();
    const forbidden = vi.fn<typeof fetch>(() =>
      Promise.resolve(problem(403, "govpolicy_read_forbidden")),
    );
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("t"),
      fetchImpl: forbidden,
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
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
  });

  it("shows an empty state without bindings", async () => {
    setup([]);
    expect(await screen.findByTestId("empty-state")).toHaveTextContent(STRINGS.empty);
  });
});
