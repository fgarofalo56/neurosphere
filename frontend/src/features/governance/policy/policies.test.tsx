import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { PoliciesPage } from "./PoliciesPage";
import { PolicyPage } from "./PolicyPage";
import { POLICY_STRINGS } from "./policyStrings";
import { SDK_STATEMENT } from "./capabilities";
import { SHARED_STRINGS } from "./strings";
import { canonicalIdsOutsideSlot } from "../shared/idSlotSupport";

// SYNTHETIC mock data only; the page is rendered against the real PRP-106 mock handler.

// The mock lives under tests/ (Node-typed, `.ts` import paths), outside this project's tsc
// scope, so it is loaded at run time through a variable specifier and typed here by shape.
interface GovernanceMock {
  readonly handle: (ctx: unknown) => boolean;
  readonly resetGovernancePolicy: () => void;
}
const MOCK_MODULE = "../../../../tests/mock-api/features/governance-policy.ts";
const mock = (await import(/* @vite-ignore */ MOCK_MODULE)) as GovernanceMock;
const { handle, resetGovernancePolicy } = mock;

const GOVPOLICY_DOMAIN = "commercial:e2e:sandbox:domain:finance";
const GOVPOLICY_DOMAIN_EMPTY = "commercial:e2e:sandbox:domain:empty";
const GOVPOLICY_DOMAIN_FORBIDDEN = "commercial:e2e:sandbox:domain:restricted";
const GOVPOLICY_DOMAIN_ENGINE_OFF = "commercial:e2e:sandbox:domain:engine-off";
const POLICY_PII_ID = "pol-pii-001";
const POLICY_DRAFT_ID = "pol-ent-draft-001";
const POLICY_DRAFT_READY_ID = "pol-owner-draft-001";
const POLICY_RETIRED_ID = "pol-legacy-001";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
beforeEach(resetGovernancePolicy);
afterEach(cleanup);

type Override = (url: URL, init: RequestInit | undefined) => Response | undefined;

/** Adapts the mock handler to `fetch`: the page talks to the same routes as the e2e suite. */
function mockFetch(role: string, override?: Override): ReturnType<typeof vi.fn<typeof fetch>> {
  return vi.fn<typeof fetch>(async (input, init) => {
    const url = new URL(String(input));
    const custom = override?.(url, init);
    if (custom !== undefined) return custom;
    const headers: Record<string, string> = {};
    new Headers(init?.headers).forEach((value, key) => {
      headers[key.toLowerCase()] = value;
    });
    let status = 200;
    let outHeaders: Record<string, string> = {};
    let text = "";
    let done: () => void = () => undefined;
    const finished = new Promise<void>((resolve) => {
      done = resolve;
    });
    const ctx = {
      req: { method: init?.method ?? "GET", headers },
      res: {
        writeHead: (s: number, h: Record<string, string>) => {
          status = s;
          outHeaders = h;
        },
        end: (t?: string) => {
          text = t ?? "";
          done();
        },
      },
      url,
      cors: {},
      readBody: () => Promise.resolve(typeof init?.body === "string" ? init.body : ""),
      authorized: true,
      role,
      correlationId: "corr-test",
    };
    if (!handle(ctx)) return new Response("{}", { status: 404 });
    await finished;
    return new Response(status === 204 ? null : text, { status, headers: outHeaders });
  });
}

function setup(path: string, opts: { role?: string; override?: Override } = {}) {
  const fetchImpl = mockFetch(opts.role ?? "admin", opts.override);
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    [
      { path: "/governance/policies", element: <PoliciesPage /> },
      { path: "/governance/policy", element: <PolicyPage /> },
      { path: "/governance/policy/edit", element: <p>editor</p> },
      { path: "*", element: <p>elsewhere</p> },
    ],
    { initialEntries: [path] },
  );
  const view = render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return { fetchImpl, router, ...view };
}

const enc = encodeURIComponent;
const listPath = (domain: string): string => `/governance/policies?domain_id=${enc(domain)}`;
const policyPath = (id: string, version?: number): string =>
  `/governance/policy?domain_id=${enc(GOVPOLICY_DOMAIN)}&policy_id=${enc(id)}${
    version === undefined ? "" : `&version=${version}`
  }`;

function posts(fetchImpl: ReturnType<typeof mockFetch>) {
  return fetchImpl.mock.calls
    .filter((c) => (c[1]?.method ?? "GET") === "POST")
    .map((c) => ({
      url: new URL(String(c[0])),
      body: JSON.parse(String(c[1]?.body)) as Record<string, unknown>,
    }));
}

const problem = (status: number, code: string, reason: string, detail = reason): Response =>
  new Response(
    JSON.stringify({
      type: "about:blank",
      title: code,
      status,
      detail,
      code,
      reason,
      retryable: false,
      correlation_id: "corr-x",
    }),
    { status, headers: { "content-type": "application/problem+json" } },
  );

describe("PoliciesPage", () => {
  it("lists a draft, a published and a retired policy with status, mode, severity, rules and version", async () => {
    setup(listPath(GOVPOLICY_DOMAIN));
    const rows = await screen.findAllByTestId("policy-row");
    expect(rows).toHaveLength(4);
    const byId = (name: string): HTMLElement => {
      const row = rows.find((r) => within(r).queryByRole("link", { name }) !== null);
      if (row === undefined) throw new Error(`no row for ${name}`);
      return row;
    };
    const published = byId("PII handling");
    expect(within(published).getByText("Published")).toBeInTheDocument();
    expect(within(published).getByText("Audit (record only)")).toBeInTheDocument();
    expect(within(published).getByText("High")).toBeInTheDocument();
    expect(within(published).getByText("v2")).toBeInTheDocument();
    expect(within(published).getByText("3")).toBeInTheDocument();
    expect(within(byId("Two owners")).getByText("Draft")).toBeInTheDocument();
    expect(within(byId("Legacy registration")).getByText("Retired")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Current version" })).toBeInTheDocument();
  });

  it("links each policy to its page and offers a New policy link", async () => {
    setup(listPath(GOVPOLICY_DOMAIN));
    const link = await screen.findByRole("link", { name: "PII handling" });
    expect(link.getAttribute("href")).toContain("/governance/policy?");
    expect(link.getAttribute("href")).toContain(`policy_id=${POLICY_PII_ID}`);
    const fresh = screen.getByRole("link", { name: "New policy" });
    expect(fresh.getAttribute("href")).toContain("/governance/policy/edit?");
    expect(fresh.getAttribute("href")).not.toContain("policy_id=");
  });

  it("shows the empty state for a domain without policies", async () => {
    setup(listPath(GOVPOLICY_DOMAIN_EMPTY));
    expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
    expect(screen.queryByTestId("policy-row")).toBeNull();
  });

  it("shows the forbidden state, not an error, on a 403", async () => {
    setup(listPath(GOVPOLICY_DOMAIN_FORBIDDEN));
    const denied = await screen.findByTestId("forbidden-state");
    expect(within(denied).getByText("No access")).toBeInTheDocument();
    expect(screen.queryByTestId("error-state")).toBeNull();
  });

  it("shows engine-off as Not enabled with a link to the admin page, not as a failure", async () => {
    setup(listPath(GOVPOLICY_DOMAIN_ENGINE_OFF));
    const off = await screen.findByTestId("engine-off");
    expect(within(off).getByText("Not enabled")).toBeInTheDocument();
    expect(within(off).getByRole("link").getAttribute("href")).toBe("/admin/system");
    expect(screen.queryByTestId("error-state")).toBeNull();
  });

  it("shows a load error with a retry for other failures", async () => {
    setup(listPath(GOVPOLICY_DOMAIN), {
      override: () => problem(500, "dependency_transient", "store_down"),
    });
    expect(await screen.findByTestId("error-state")).toBeInTheDocument();
  });

  it("pages with the server cursor", async () => {
    const view = (id: string): Record<string, unknown> => ({
      policy: {
        policy_id: id,
        policy_version: 1,
        status: "draft",
        display_name: `Policy ${id}`,
        mode: "audit",
        severity: "low",
        rules: [{ rule_id: "r", kind: "required_owner", params: {} }],
      },
      etag: '"e"',
      policy_digest: "d",
      publish_refusals: [],
    });
    const user = userEvent.setup();
    const { fetchImpl } = setup(listPath(GOVPOLICY_DOMAIN), {
      override: (url) => {
        if (!url.pathname.endsWith("/policies")) return undefined;
        const second = url.searchParams.get("cursor") === "next-1";
        return new Response(
          JSON.stringify({
            items: [view(second ? "pol-b" : "pol-a")],
            next_cursor: second ? null : "next-1",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      },
    });
    expect(await screen.findByRole("link", { name: "Policy pol-a" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: POLICY_STRINGS.list.loadMore }));
    expect(await screen.findByRole("link", { name: "Policy pol-b" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Policy pol-a" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: POLICY_STRINGS.list.loadMore })).toBeNull();
    const second = fetchImpl.mock.calls.map((c) => new URL(String(c[0]))).at(-1);
    expect(second?.searchParams.get("cursor")).toBe("next-1");
    expect(second?.searchParams.get("limit")).toBe("25");
  });
});

describe("PolicyPage: published policy", () => {
  it("shows facts, rules as labelled fields, versions and the diff of the last two versions", async () => {
    setup(policyPath(POLICY_PII_ID));
    expect(await screen.findByTestId("policy-status")).toHaveTextContent("Published");
    const cards = await screen.findAllByTestId("rule-card");
    expect(cards).toHaveLength(3);
    const sensitivity = cards.find((c) => within(c).queryByText("sensitivity-access") !== null);
    expect(sensitivity).toBeDefined();
    expect(within(sensitivity as HTMLElement).getByText("access")).toBeInTheDocument();
    expect(within(sensitivity as HTMLElement).getByText("read_or_write")).toBeInTheDocument();
    expect(
      within(sensitivity as HTMLElement).getByText("sensitivity_categories[0]"),
    ).toBeInTheDocument();

    const versions = await screen.findByRole("table", { name: "Versions of this policy" });
    expect(within(versions).getByText("v1")).toBeInTheDocument();
    expect(within(versions).getByText(/^v2/)).toBeInTheDocument();

    const diff = await screen.findByTestId("version-diff");
    expect(
      within(screen.getByTestId("diff-added")).getByText(/attestation-fresh/),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("diff-removed")).getByText(/owner-required/),
    ).toBeInTheDocument();
    const changed = within(screen.getByTestId("diff-changed"));
    expect(changed.getByText("model-allow")).toBeInTheDocument();
    expect(changed.getByText("allowed_models[1].model_name")).toBeInTheDocument();
    expect(changed.getByText("gpt-4.1-mini")).toBeInTheDocument();
    expect(diff).toBeInTheDocument();
  });

  it("shows an identical diff when both sides are the same version", async () => {
    const user = userEvent.setup();
    setup(policyPath(POLICY_PII_ID));
    const to = await screen.findByTestId("diff-to");
    await user.selectOptions(to, "1");
    expect(await screen.findByText(POLICY_STRINGS.versions.compareSame)).toBeInTheDocument();
    expect(screen.queryByTestId("version-diff")).toBeNull();
  });

  it("switches version through the switcher", async () => {
    const user = userEvent.setup();
    const { router } = setup(policyPath(POLICY_PII_ID));
    const switcher = await screen.findByTestId("version-switcher");
    await user.selectOptions(switcher, "1");
    await waitFor(() => expect(router.state.location.search).toContain("version=1"));
    await waitFor(() => expect(screen.getByTestId("policy-status")).toHaveTextContent("Retired"));
    expect(screen.queryByRole("button", { name: POLICY_STRINGS.stage.retire })).toBeNull();
    expect(screen.queryByRole("button", { name: POLICY_STRINGS.stage.publish })).toBeNull();
  });

  it("shows every binding with point, target, mode, state and the capability statement", async () => {
    setup(policyPath(POLICY_PII_ID));
    const gateway = await screen.findByTestId("binding-row-gateway");
    expect(within(gateway).getByText("Gateway")).toBeInTheDocument();
    expect(within(gateway).getByText(/^Can block: /)).toBeInTheDocument();
    expect(within(gateway).getByText("Applied")).toBeInTheDocument();
    const sdk = await screen.findByTestId("binding-row-sdk");
    expect(within(sdk).getByText(SDK_STATEMENT)).toBeInTheDocument();
    expect(SDK_STATEMENT).toContain("cooperative, not a control");
    expect(within(sdk).queryByText(/Can block/)).toBeNull();
  });

  it("states that a point that cannot block cannot block", async () => {
    setup(policyPath(POLICY_DRAFT_ID));
    const budget = await screen.findByTestId("binding-row-budget");
    expect(within(budget).getByText(/^Cannot block: /)).toBeInTheDocument();
    expect(within(budget).queryByText(/Can block/)).toBeNull();
  });

  it("retire shows the returned intent and keeps the server's status", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(policyPath(POLICY_PII_ID));
    await user.click(await screen.findByRole("button", { name: POLICY_STRINGS.stage.retire }));
    const result = await screen.findByTestId("stage-result");
    expect(within(result).getByTestId("intent-state")).toHaveTextContent("validated");
    expect(within(result).getByTestId("intent-kind")).toHaveTextContent(
      "governance_policy_publish",
    );
    expect(within(result).getByTestId("intent-target")).toHaveTextContent(POLICY_PII_ID);
    expect(within(result).getByTestId("intent-version")).toHaveTextContent("v2");
    expect(within(result).getByTestId("intent-reason")).toHaveTextContent("advisory");
    expect(within(result).getByTestId("intent-advisory")).toBeInTheDocument();
    expect(
      within(result)
        .getByRole("link", { name: POLICY_STRINGS.stage.openAction })
        .getAttribute("href"),
    ).toContain("/actions/detail?intent_id=");
    // The mock keeps the policy published: the page says so and never claims otherwise.
    expect(screen.getByTestId("policy-status")).toHaveTextContent("Published");
    expect(screen.getByTestId("stage-status-line")).toHaveTextContent("published");
    const [call] = posts(fetchImpl);
    expect(call?.url.pathname).toMatch(/\/policies\/pol-pii-001\/retire$/);
    expect(call?.body["version"]).toBe(2);
    expect(String(call?.body["idempotency_key"])).toMatch(/^[A-Za-z0-9._:-]{16,128}$/);
  });
});

describe("PolicyPage: draft policy", () => {
  it("publish shows the intent and the policy stays a draft", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(policyPath(POLICY_DRAFT_READY_ID));
    expect(await screen.findByTestId("policy-status")).toHaveTextContent("Draft");
    expect(
      screen.getByRole("link", { name: POLICY_STRINGS.page.editDraft }).getAttribute("href"),
    ).toContain(`policy_id=${POLICY_DRAFT_READY_ID}`);
    await user.click(screen.getByRole("button", { name: POLICY_STRINGS.stage.publish }));
    const result = await screen.findByTestId("stage-result");
    expect(within(result).getByTestId("intent-state")).toHaveTextContent("validated");
    expect(within(result).getByTestId("intent-kind")).toHaveTextContent(
      "governance_policy_publish",
    );
    expect(within(result).getByTestId("intent-version")).toHaveTextContent("v1");
    expect(screen.getByTestId("policy-status")).toHaveTextContent("Draft");
    expect(screen.queryByText(/applied|published successfully/i)).toBeNull();
    const [call] = posts(fetchImpl);
    expect(call?.url.pathname).toMatch(/\/publish$/);
    expect(String(call?.body["idempotency_key"])).toMatch(/^[A-Za-z0-9._:-]{16,128}$/);
  });

  it("uses a fresh idempotency key per attempt", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(policyPath(POLICY_DRAFT_READY_ID));
    const button = await screen.findByRole("button", { name: POLICY_STRINGS.stage.publish });
    await user.click(button);
    await screen.findByTestId("stage-result");
    await user.click(screen.getByRole("button", { name: POLICY_STRINGS.stage.publish }));
    await waitFor(() => expect(posts(fetchImpl)).toHaveLength(2));
    const keys = posts(fetchImpl).map((c) => c.body["idempotency_key"]);
    expect(new Set(keys).size).toBe(2);
  });

  it("shows publish refusals with their reason codes and the unavailable-kind warning", async () => {
    setup(policyPath(POLICY_DRAFT_ID));
    const refusals = await screen.findByTestId("publish-refusals");
    expect(within(refusals).getAllByText("rule_kind_unavailable").length).toBeGreaterThan(0);
    expect(within(refusals).getByText("/rules/1/kind")).toBeInTheDocument();
    expect(await screen.findByTestId("rule-unavailable")).toHaveTextContent("content_rule");
  });

  it("shows the server's 422 reason when a publish is refused", async () => {
    const user = userEvent.setup();
    setup(policyPath(POLICY_DRAFT_ID));
    await user.click(await screen.findByRole("button", { name: POLICY_STRINGS.stage.publish }));
    const error = await screen.findByTestId("stage-error");
    expect(error).toHaveTextContent("rule_kind_unavailable");
    expect(screen.queryByTestId("stage-result")).toBeNull();
    expect(screen.getByTestId("policy-status")).toHaveTextContent("Draft");
  });

  it("shows enforce_requires_mode_change when the server refuses an enforce draft", async () => {
    const user = userEvent.setup();
    setup(policyPath(POLICY_DRAFT_READY_ID), {
      override: (url, init) =>
        url.pathname.endsWith("/publish") && init?.method === "POST"
          ? problem(422, "invalid_schema", "enforce_requires_mode_change")
          : undefined,
    });
    await user.click(await screen.findByRole("button", { name: POLICY_STRINGS.stage.publish }));
    const error = await screen.findByTestId("stage-error");
    expect(error).toHaveTextContent("enforce_requires_mode_change");
    expect(error).toHaveTextContent("mode-change");
  });

  it("renders an unknown rule kind read-only with the no-editor text", async () => {
    setup(policyPath(POLICY_DRAFT_ID));
    const cards = await screen.findAllByTestId("rule-card");
    const unknown = cards.find((c) => within(c).queryByText("entitlement-check") !== null);
    expect(unknown).toBeDefined();
    const note = within(unknown as HTMLElement).getByTestId("rule-read-only");
    expect(note).toHaveTextContent(SHARED_STRINGS.noEditor);
    expect(within(unknown as HTMLElement).getByText("identity_entitlement")).toBeInTheDocument();
    expect(within(unknown as HTMLElement).getByText("entitlement_group")).toBeInTheDocument();
    expect(within(unknown as HTMLElement).queryByRole("textbox")).toBeNull();
  });
});

describe("PolicyPage: other states", () => {
  it("shows a retired policy with no publish or retire button", async () => {
    setup(policyPath(POLICY_RETIRED_ID));
    expect(await screen.findByTestId("policy-status")).toHaveTextContent("Retired");
    expect(screen.queryByRole("button", { name: POLICY_STRINGS.stage.publish })).toBeNull();
    expect(screen.queryByRole("button", { name: POLICY_STRINGS.stage.retire })).toBeNull();
    expect(screen.queryByRole("link", { name: POLICY_STRINGS.page.editDraft })).toBeNull();
    expect(await screen.findByText(POLICY_STRINGS.versions.compareNeedTwo)).toBeInTheDocument();
  });

  it("shows not found for an unknown policy", async () => {
    setup(policyPath("pol-does-not-exist"));
    expect(await screen.findByTestId("policy-not-found")).toBeInTheDocument();
  });

  it("shows the forbidden state on a 403", async () => {
    setup(
      `/governance/policy?domain_id=${enc(GOVPOLICY_DOMAIN_FORBIDDEN)}&policy_id=${POLICY_PII_ID}`,
    );
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
  });

  it("shows engine-off as unavailable", async () => {
    setup(
      `/governance/policy?domain_id=${enc(GOVPOLICY_DOMAIN_ENGINE_OFF)}&policy_id=${POLICY_PII_ID}`,
    );
    expect(await screen.findByTestId("engine-off")).toBeInTheDocument();
  });

  it("asks for a policy when none is chosen", async () => {
    setup(`/governance/policy?domain_id=${enc(GOVPOLICY_DOMAIN)}`);
    expect(await screen.findByTestId("policy-required")).toBeInTheDocument();
  });

  it("shows the refusal when the role may not publish", async () => {
    const user = userEvent.setup();
    setup(policyPath(POLICY_DRAFT_READY_ID), { role: "analyst" });
    await user.click(await screen.findByRole("button", { name: POLICY_STRINGS.stage.publish }));
    expect(await screen.findByTestId("stage-error")).toHaveTextContent(
      POLICY_STRINGS.stage.forbidden,
    );
  });
});

describe("PRP-142 item 10: policies as sentences, names and next steps", () => {
  it("shows each policy as a plain sentence with the rule kind and id secondary", async () => {
    setup(listPath(GOVPOLICY_DOMAIN));
    const rows = await screen.findAllByTestId("policy-row");
    for (const row of rows) {
      const sentence = within(row).getByTestId("policy-sentence").textContent ?? "";
      expect(sentence.length).toBeGreaterThan(10);
      expect(sentence.endsWith(".")).toBe(true);
      // The enum value never stands in for the sentence.
      expect(sentence).not.toMatch(/^[a-z]+_[a-z_]+$/);
    }
    const published = rows.find((r) => within(r).queryByText("PII handling") !== null);
    expect(published).toBeDefined();
    expect(within(published as HTMLElement).getByText(/Rule kind:/)).toBeInTheDocument();
    const idSlot = (published as HTMLElement).querySelector('[data-slot="entity-id"]');
    expect(idSlot?.textContent).toBe(POLICY_PII_ID);
  });

  it("the page top is one short sentence", async () => {
    setup(listPath(GOVPOLICY_DOMAIN));
    await screen.findAllByTestId("policy-row");
    const summary = document.querySelector('[data-slot="page-summary"]');
    expect((summary?.textContent ?? "").length).toBeLessThanOrEqual(160);
  });

  it("an empty domain names the next step and links to it", async () => {
    setup(listPath(GOVPOLICY_DOMAIN_EMPTY));
    const empty = await screen.findByTestId("empty-state");
    const link = within(empty).getByRole("link", { name: "New policy" });
    expect(link.getAttribute("href")).toBe(
      `/governance/policy/edit?domain_id=${enc(GOVPOLICY_DOMAIN_EMPTY)}`,
    );
  });

  it("a policy page states each rule as a sentence and keeps ids inside the id slot", async () => {
    setup(policyPath(POLICY_PII_ID));
    const cards = await screen.findAllByTestId("rule-card");
    for (const card of cards) {
      expect(within(card).getByTestId("rule-sentence").textContent ?? "").not.toBe("");
    }
    await screen.findByTestId("binding-row-gateway");
    expect(canonicalIdsOutsideSlot(document.body)).toEqual([]);
  });

  it("a missing policy links back to the list", async () => {
    setup(policyPath("pol-nope"));
    const missing = await screen.findByTestId("policy-not-found");
    expect(within(missing).getByRole("link").getAttribute("href")).toBe(
      `/governance/policies?domain_id=${enc(GOVPOLICY_DOMAIN)}`,
    );
  });

  it("an unselected policy links back to the list", async () => {
    setup(`/governance/policy?domain_id=${enc(GOVPOLICY_DOMAIN)}`);
    const required = await screen.findByTestId("policy-required");
    expect(within(required).getByRole("link").getAttribute("href")).toBe(
      `/governance/policies?domain_id=${enc(GOVPOLICY_DOMAIN)}`,
    );
  });
});
