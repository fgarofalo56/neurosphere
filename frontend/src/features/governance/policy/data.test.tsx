import { QueryClient } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { QueryProvider, StaleVersionError, createApiClient, type ApiClient } from "../../../api";
import {
  GOVPOLICY_KEYS,
  flattenCursorPages,
  useBindings,
  useCreatePolicy,
  useExceptions,
  useGovernanceStatus,
  usePolicies,
  usePolicy,
  usePolicyVersions,
  usePublishPolicy,
  useRequestException,
  useRetirePolicy,
  useSaveDraft,
  useViolation,
  useViolations,
} from "./data";
import {
  actionIntentHref,
  auditHref,
  bindingsPath,
  evidenceHref,
  exceptionRequestsPath,
  exceptionsHref,
  exceptionsPath,
  interactionHref,
  policiesHref,
  policiesPath,
  policyDraftPath,
  policyEditHref,
  policyHref,
  policyPath,
  policyPublishPath,
  policyRetirePath,
  policyVersionsPath,
  reviewItemHref,
  statusPath,
  violationHref,
  violationPath,
  violationsHref,
  violationsPath,
} from "./paths";
import type { PolicyDraftBody } from "./types";

const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const D = encodeURIComponent(DOMAIN);

interface Call {
  readonly method: string;
  readonly url: URL;
  readonly ifMatch: string | null;
  readonly body: unknown;
}

function harness(respond: (call: Call) => Response): {
  calls: Call[];
  client: ApiClient;
  queryClient: QueryClient;
  wrapper: (props: { children: ReactNode }) => ReactNode;
} {
  const calls: Call[] = [];
  const fetchImpl = ((input: RequestInfo | URL, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    const call: Call = {
      method: init?.method ?? "GET",
      url: new URL(String(input)),
      ifMatch: headers.get("If-Match"),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    return Promise.resolve(respond(call));
  }) as typeof fetch;
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }): ReactNode => (
    <QueryProvider client={client} queryClient={queryClient}>
      {children}
    </QueryProvider>
  );
  return { calls, client, queryClient, wrapper };
}

const ok = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const policyView = (id: string, etag = '"e1"'): Record<string, unknown> => ({
  policy: { policy_id: id, policy_version: 1, status: "draft", rules: [] },
  etag,
  policy_digest: "digest-synth",
  publish_refusals: [],
});

describe("path builders", () => {
  it("builds every router path under the prefix with the domain encoded", () => {
    const root = `/api/v1/governance/policy/domains/${D}`;
    expect(policiesPath(DOMAIN)).toBe(`${root}/policies`);
    expect(policyPath(DOMAIN, "pol-a")).toBe(`${root}/policies/pol-a`);
    expect(policyVersionsPath(DOMAIN, "pol-a")).toBe(`${root}/policies/pol-a/versions`);
    expect(policyDraftPath(DOMAIN, "pol-a")).toBe(`${root}/policies/pol-a/draft`);
    expect(policyPublishPath(DOMAIN, "pol-a")).toBe(`${root}/policies/pol-a/publish`);
    expect(policyRetirePath(DOMAIN, "pol-a")).toBe(`${root}/policies/pol-a/retire`);
    expect(violationsPath(DOMAIN)).toBe(`${root}/violations`);
    expect(violationPath(DOMAIN, "viol-1")).toBe(`${root}/violations/viol-1`);
    expect(exceptionRequestsPath(DOMAIN, "viol-1")).toBe(
      `${root}/violations/viol-1/exception-requests`,
    );
    expect(exceptionsPath(DOMAIN)).toBe(`${root}/exceptions`);
    expect(bindingsPath(DOMAIN)).toBe(`${root}/bindings`);
    expect(statusPath()).toBe("/api/v1/governance/policy/status");
  });

  it("builds app links with the shell's domain_id", () => {
    const query = (href: string): URLSearchParams => new URL(href, "http://x").searchParams;
    expect(policiesHref(DOMAIN)).toMatch(/^\/governance\/policies\?/);
    expect(query(policyHref(DOMAIN, "pol-a", 2)).get("version")).toBe("2");
    expect(query(policyHref(DOMAIN, "pol-a")).has("version")).toBe(false);
    expect(policyEditHref(DOMAIN)).toMatch(/^\/governance\/policy\/edit\?/);
    expect(query(policyEditHref(DOMAIN)).has("policy_id")).toBe(false);
    expect(query(policyEditHref(DOMAIN, "pol-a")).get("policy_id")).toBe("pol-a");
    expect(query(violationHref(DOMAIN, "viol-1")).get("violation_id")).toBe("viol-1");
    expect(violationsHref(DOMAIN)).toMatch(/^\/governance\/violations\?/);
    expect(exceptionsHref(DOMAIN)).toMatch(/^\/governance\/exceptions\?/);
    expect(query(policyHref(DOMAIN, "pol-a")).get("domain_id")).toBe(DOMAIN);
  });

  it("maps evidence kinds to the four pages and everything else to null", () => {
    expect(evidenceHref(DOMAIN, "catalog_entity", "ent:1")).toBe(
      "/catalog/entity?entity_id=ent%3A1",
    );
    expect(evidenceHref(DOMAIN, "relation", "edge:1")).toBe("/catalog/edge?edge_id=edge%3A1");
    expect(evidenceHref(DOMAIN, "interaction_record", "int-1")).toBe(
      interactionHref(DOMAIN, "int-1"),
    );
    expect(
      new URL(interactionHref(DOMAIN, "int-1"), "http://x").searchParams.get("interaction_id"),
    ).toBe("int-1");
    expect(evidenceHref(DOMAIN, "audit_record", "aud-1")).toBe(auditHref(DOMAIN));
    expect(auditHref(DOMAIN)).toBe(`/audit?audit_domain=${D}`);
    for (const kind of ["aggregate_window", "telemetry_event", "budget_status", "future_kind"]) {
      expect(evidenceHref(DOMAIN, kind, "ref-1")).toBeNull();
    }
    expect(reviewItemHref("review-1")).toBe("/review/item?item_id=review-1");
    expect(actionIntentHref("intent-1")).toBe("/actions/detail?intent_id=intent-1");
  });
});

describe("read hooks", () => {
  it("pages the policy list with the server cursor", async () => {
    const { calls, wrapper } = harness((call) =>
      call.url.searchParams.get("cursor") === null
        ? ok({ items: [policyView("pol-a")], next_cursor: "page-1" })
        : ok({ items: [policyView("pol-b")], next_cursor: null }),
    );
    const { result } = renderHook(() => usePolicies(DOMAIN), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());
    expect(result.current.hasNextPage).toBe(true);
    await act(async () => {
      await result.current.fetchNextPage();
    });
    await waitFor(() => expect(result.current.hasNextPage).toBe(false));
    expect(flattenCursorPages(result.current.data).map((v) => v.policy.policy_id)).toEqual([
      "pol-a",
      "pol-b",
    ]);
    expect(calls[0]?.url.pathname).toBe(policiesPath(DOMAIN));
    expect(calls[1]?.url.searchParams.get("cursor")).toBe("page-1");
  });

  it("sends only the filters that are set, under their API names", async () => {
    const { calls, wrapper } = harness(() => ok({ items: [], next_cursor: null }));
    const { result } = renderHook(
      () => useViolations(DOMAIN, { status: "open", policyId: "pol-a", ruleId: undefined }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.data).toBeDefined());
    const q = calls[0]?.url.searchParams;
    expect(q?.get("status")).toBe("open");
    expect(q?.get("policy_id")).toBe("pol-a");
    expect(q?.has("rule_id")).toBe(false);
    expect(q?.has("severity")).toBe(false);
    expect(flattenCursorPages(result.current.data)).toEqual([]);
  });

  it("reads exceptions, one violation, versions, bindings and status", async () => {
    const { calls, wrapper } = harness((call) =>
      call.url.pathname.endsWith("/exceptions")
        ? ok({ items: [], next_cursor: null })
        : ok({ items: [], rule_kinds: [], runs: [], runs_truncated: false, points: [] }),
    );
    const { result } = renderHook(
      () => ({
        ex: useExceptions(DOMAIN, { status: "requested", violationId: "viol-1" }),
        v: useViolation({ domainId: DOMAIN, violationId: "viol-1" }),
        vs: usePolicyVersions({ domainId: DOMAIN, policyId: "pol-a" }),
        b: useBindings({ domainId: DOMAIN, point: "sdk" }),
        s: useGovernanceStatus({}),
        p: usePolicy({ domainId: DOMAIN, policyId: "pol-a", version: 2 }),
      }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.s.data).toBeDefined());
    await waitFor(() => expect(calls.length).toBe(6));
    const find = (suffix: string): Call | undefined =>
      calls.find((c) => c.url.pathname.endsWith(suffix));
    expect(find("/exceptions")?.url.searchParams.get("violation_id")).toBe("viol-1");
    expect(find("/violations/viol-1")).toBeDefined();
    expect(find("/policies/pol-a/versions")).toBeDefined();
    expect(find("/bindings")?.url.searchParams.get("point")).toBe("sdk");
    expect(find("/status")).toBeDefined();
    expect(find("/policies/pol-a")?.url.searchParams.get("version")).toBe("2");
  });

  it("surfaces a 403 as an error, never as empty data", async () => {
    const { wrapper } = harness(() =>
      ok({ code: "forbidden", status: 403, title: "forbidden" }, 403),
    );
    const { result } = renderHook(() => usePolicies(DOMAIN), { wrapper });
    await waitFor(() => expect(result.current.error).not.toBeNull());
    expect(result.current.error?.code).toBe("forbidden");
    expect(result.current.data).toBeUndefined();
  });
});

describe("mutation hooks", () => {
  const draft: PolicyDraftBody = {
    display_name: "Two owners",
    mode: "audit",
    severity: "medium",
    rules: [
      {
        rule_id: "owner-two",
        kind: "required_owner",
        applies_to: {},
        params: { min_owners: 2 },
      },
    ],
  };

  it("saves a draft with the loaded ETag as If-Match and invalidates the policy queries", async () => {
    const { calls, wrapper, queryClient } = harness(() => ok(policyView("pol-a", '"e2"')));
    const read = renderHook(() => usePolicy({ domainId: DOMAIN, policyId: "pol-a" }), { wrapper });
    await waitFor(() => expect(read.result.current.data?.etag).toBe('"e2"'));
    const { result } = renderHook(() => useSaveDraft(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({
        domainId: DOMAIN,
        policyId: "pol-a",
        body: draft,
        etag: read.result.current.data?.etag ?? "",
      });
    });
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url.pathname).toBe(policyDraftPath(DOMAIN, "pol-a"));
    expect(put?.ifMatch).toBe('"e2"');
    expect(put?.body).toEqual(draft);
    expect(
      queryClient.getQueryState([GOVPOLICY_KEYS.policy, { domainId: DOMAIN, policyId: "pol-a" }])
        ?.isInvalidated,
    ).toBeDefined();
    // The read ran again after the invalidation.
    await waitFor(() => expect(calls.filter((c) => c.method === "GET").length).toBeGreaterThan(1));
  });

  it("surfaces a stale save as StaleVersionError and does not retry", async () => {
    const { calls, wrapper } = harness(() =>
      ok(
        { code: "stale_version", reason: "policy_modified", status: 409, title: "stale version" },
        409,
      ),
    );
    const { result } = renderHook(() => useSaveDraft(), { wrapper });
    await act(async () => {
      await result.current
        .mutateAsync({ domainId: DOMAIN, policyId: "pol-a", body: draft, etag: '"old"' })
        .catch(() => undefined);
    });
    await waitFor(() => expect(result.current.error).toBeInstanceOf(StaleVersionError));
    expect(result.current.error?.problem?.reason).toBe("policy_modified");
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1);
  });

  it("creates a policy, and posts publish, retire and the exception request to their routes", async () => {
    const { calls, wrapper } = harness((call) =>
      ok(
        call.url.pathname.endsWith("exception-requests") ? { review_item_id: "review-1" } : {},
        201,
      ),
    );
    const { result } = renderHook(
      () => ({
        create: useCreatePolicy(),
        publish: usePublishPolicy(),
        retire: useRetirePolicy(),
        exception: useRequestException(),
      }),
      { wrapper },
    );
    const stage = { version: 2, idempotency_key: ["idem", "key", "0123456789"].join("-") };
    await act(async () => {
      await result.current.create.mutateAsync({
        domainId: DOMAIN,
        body: { ...draft, policy_id: "pol-new-001" },
      });
      await result.current.publish.mutateAsync({
        domainId: DOMAIN,
        policyId: "pol-a",
        body: stage,
      });
      await result.current.retire.mutateAsync({ domainId: DOMAIN, policyId: "pol-a", body: stage });
      await result.current.exception.mutateAsync({
        domainId: DOMAIN,
        violationId: "viol-1",
        body: {
          justification_code: "business_continuity",
          justification_text: "Synthetic text.",
          expires_at: "2027-01-01T00:00:00Z",
        },
      });
    });
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.url.pathname);
    expect(posts).toEqual([
      policiesPath(DOMAIN),
      policyPublishPath(DOMAIN, "pol-a"),
      policyRetirePath(DOMAIN, "pol-a"),
      exceptionRequestsPath(DOMAIN, "viol-1"),
    ]);
    expect(calls.find((c) => c.url.pathname.endsWith("/publish"))?.body).toEqual(stage);
    expect(calls.some((c) => c.ifMatch !== null)).toBe(false);
  });
});
