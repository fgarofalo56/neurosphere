import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api";
import { ViolationPage } from "./ViolationPage";
import { ViolationsPage } from "./ViolationsPage";
import { VIOLATION_LINKS } from "./violationLinks";
import { VIOLATION_STRINGS } from "./violationStrings";
import { canonicalIdsOutsideSlot } from "../shared/idSlotSupport";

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
const LIST = `/governance/violations?domain_id=${D}`;
const DETAIL = (id: string): string => `/governance/violation?domain_id=${D}&violation_id=${id}`;

function violation(id: string, over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    schema_version: "1.0.0",
    violation_id: id,
    cloud: "commercial",
    customer_id: "e2e",
    domain_id: DOMAIN,
    policy_id: "pol-a",
    policy_version: 2,
    rule_id: "rule-model",
    rule_kind: "model_allow_list",
    severity: "high",
    subject: { canonical_id: `subject-${id}`, entity_type: "model_deployment" },
    status: "open",
    dedup_key: `dedup-${id}`,
    first_seen_at: "2026-11-05T08:00:00Z",
    last_seen_at: "2026-11-09T12:00:00Z",
    occurrence_count: 4,
    evidence: [],
    exception_id: null,
    resolution: null,
    correlation_id: `corr-${id}`,
    evaluator_version: "eval-1",
    ...over,
  };
}

const view = (doc: Record<string, unknown>): Record<string, unknown> => ({
  violation: doc,
  etag: '"e1"',
});

function problem(status: number, code: string, reason: string): Response {
  return new Response(
    JSON.stringify({
      schema_version: "1.0.0",
      type: "https://neurosphere.invalid/problems/x",
      title: code,
      status,
      code,
      reason,
      retryable: status === 503,
      correlation_id: "corr-test",
    }),
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

type Responder = (url: URL) => Response | undefined;

function setup(path: string, responder: Responder, links?: Parameters<typeof ViolationPage>[0]) {
  const fetchImpl = vi.fn<typeof fetch>((input) => {
    const url = new URL(String(input));
    return Promise.resolve(responder(url) ?? json({ items: [], next_cursor: null }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    [
      { path: "/governance/violations", element: <ViolationsPage /> },
      { path: "/governance/violation", element: <ViolationPage {...links} /> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return { fetchImpl };
}

function paths(fetchImpl: ReturnType<typeof setup>["fetchImpl"]): URL[] {
  return fetchImpl.mock.calls.map((c) => new URL(String(c[0])));
}

const ROOT = `/api/v1/governance/policy/domains/${D}`;

const PAGE_ONE = {
  items: [
    view(violation("viol-a")),
    view(violation("viol-b", { rule_kind: "budget", rule_id: "rule-budget", severity: "low" })),
  ],
  next_cursor: "cursor-2",
};
const PAGE_TWO = {
  items: [view(violation("viol-c", { rule_kind: "budget", status: "resolved" }))],
  next_cursor: null,
};

function listResponder(url: URL): Response | undefined {
  if (url.pathname !== `${ROOT}/violations`) return undefined;
  return json(url.searchParams.get("cursor") === "cursor-2" ? PAGE_TWO : PAGE_ONE);
}

describe("violations list", () => {
  it("lists violations from the domain path and links each row to its page", async () => {
    const { fetchImpl } = setup(LIST, listResponder);
    const rows = await screen.findAllByTestId("violation-row");
    expect(rows).toHaveLength(2);
    expect(screen.getByRole("table", { name: VIOLATION_STRINGS.list.heading })).toBeInTheDocument();
    const link = within(rows[0] as HTMLElement).getByRole("link");
    const href = new URL(link.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/governance/violation");
    expect(href.searchParams.get("violation_id")).toBe("viol-a");
    expect(href.searchParams.get("domain_id")).toBe(DOMAIN);
    expect(paths(fetchImpl)[0]?.pathname).toBe(`${ROOT}/violations`);
  });

  it("sends status, severity and policy to the server when applied", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(LIST, listResponder);
    await screen.findAllByTestId("violation-row");
    await user.selectOptions(screen.getByLabelText(VIOLATION_STRINGS.list.status), "open");
    await user.selectOptions(screen.getByLabelText(VIOLATION_STRINGS.list.severity), "high");
    await user.type(screen.getByLabelText(VIOLATION_STRINGS.list.policy), "pol-a");
    await user.click(screen.getByRole("button", { name: VIOLATION_STRINGS.list.apply }));
    await waitFor(() => {
      const last = paths(fetchImpl).at(-1);
      expect(last?.searchParams.get("status")).toBe("open");
      expect(last?.searchParams.get("severity")).toBe("high");
      expect(last?.searchParams.get("policy_id")).toBe("pol-a");
    });
  });

  it("filters rule kind on the loaded rows only and says so", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(LIST, listResponder);
    await screen.findAllByTestId("violation-row");
    expect(screen.getByText(VIOLATION_STRINGS.list.ruleKindHint)).toBeInTheDocument();
    const before = paths(fetchImpl).length;
    await user.selectOptions(screen.getByLabelText(VIOLATION_STRINGS.list.ruleKind), "budget");
    await user.click(screen.getByRole("button", { name: VIOLATION_STRINGS.list.apply }));
    await waitFor(() => expect(screen.getAllByTestId("violation-row")).toHaveLength(1));
    expect(screen.getByText(/subject-viol-b/)).toBeInTheDocument();
    // The kind is never sent: the server filters by rule_id only.
    for (const url of paths(fetchImpl).slice(before)) {
      expect(url.searchParams.has("rule_kind")).toBe(false);
    }
  });

  it("loads the next cursor page on request", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(LIST, listResponder);
    await screen.findAllByTestId("violation-row");
    await user.click(screen.getByTestId("load-more"));
    await waitFor(() => expect(screen.getAllByTestId("violation-row")).toHaveLength(3));
    expect(paths(fetchImpl).at(-1)?.searchParams.get("cursor")).toBe("cursor-2");
    expect(screen.queryByTestId("load-more")).not.toBeInTheDocument();
  });

  it("shows the empty state", async () => {
    setup(LIST, () => json({ items: [], next_cursor: null }));
    expect(await screen.findByText(VIOLATION_STRINGS.list.empty)).toBeInTheDocument();
  });

  it("shows forbidden on 403", async () => {
    setup(LIST, () => problem(403, "forbidden", "govpolicy_read_forbidden"));
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
  });

  it("shows unavailable on 503", async () => {
    setup(LIST, () => problem(503, "dependency_transient", "policy_store_unavailable"));
    expect(await screen.findByTestId("unavailable-state")).toBeInTheDocument();
  });

  it("shows a generic error on other failures", async () => {
    setup(LIST, () => problem(500, "unexpected", "boom"));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

const EVIDENCE = [
  { evidence_kind: "catalog_entity", ref: "ent-1", observed_at: "2026-11-09T12:00:00Z" },
  { evidence_kind: "relation", ref: "edge-1", observed_at: "2026-11-09T12:00:00Z" },
  { evidence_kind: "interaction_record", ref: "int-1", observed_at: "2026-11-09T12:00:00Z" },
  { evidence_kind: "audit_record", ref: "aud-1", observed_at: "2026-11-09T12:00:00Z" },
  { evidence_kind: "aggregate_window", ref: "win-1", observed_at: "2026-11-09T12:00:00Z" },
  { evidence_kind: "future_kind", ref: "fut-1", observed_at: "2026-11-09T12:00:00Z" },
];

function detailResponder(doc: Record<string, unknown>, exceptions: unknown[] = []): Responder {
  return (url) => {
    if (url.pathname === `${ROOT}/violations/${String(doc["violation_id"])}`) {
      return json(view(doc));
    }
    if (url.pathname === `${ROOT}/exceptions`)
      return json({ items: exceptions, next_cursor: null });
    return undefined;
  };
}

describe("violation page", () => {
  it("shows the facts and links the policy", async () => {
    setup(DETAIL("viol-a"), detailResponder(violation("viol-a", { evidence: EVIDENCE })));
    const detail = await screen.findByTestId("violation-detail");
    expect(within(detail).getByText("subject-viol-a")).toBeInTheDocument();
    expect(within(detail).getByText(/rule-model/)).toBeInTheDocument();
    expect(within(detail).getByTestId("occurrence-count")).toHaveTextContent("4");
    const policy = within(detail).getByRole("link", { name: "pol-a" });
    const href = new URL(policy.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/governance/policy");
    expect(href.searchParams.get("policy_id")).toBe("pol-a");
  });

  it("renders unknown for missing values, never zero", async () => {
    setup(
      DETAIL("viol-a"),
      detailResponder(violation("viol-a", { occurrence_count: null, first_seen_at: null })),
    );
    const detail = await screen.findByTestId("violation-detail");
    expect(within(detail).getByTestId("occurrence-count")).toHaveTextContent("unknown");
    expect(within(detail).getAllByText("unknown").length).toBeGreaterThanOrEqual(2);
  });

  it("links each evidence kind that has a page and shows the rest as text", async () => {
    setup(DETAIL("viol-a"), detailResponder(violation("viol-a", { evidence: EVIDENCE })));
    const items = await screen.findAllByTestId("evidence-item");
    expect(items).toHaveLength(6);
    const by = (kind: string): HTMLElement =>
      items.find((i) => i.getAttribute("data-evidence-kind") === kind) as HTMLElement;
    const hrefOf = (kind: string): URL =>
      new URL(within(by(kind)).getByRole("link").getAttribute("href") ?? "", "http://x");

    expect(hrefOf("catalog_entity").pathname).toBe("/catalog/entity");
    expect(hrefOf("relation").pathname).toBe("/catalog/edge");
    const interaction = hrefOf("interaction_record");
    expect(interaction.pathname).toBe("/interactions");
    expect(interaction.searchParams.get("interaction_id")).toBe("int-1");
    expect(interaction.searchParams.get("domain_id")).toBe(DOMAIN);

    const audit = hrefOf("audit_record");
    expect(audit.pathname).toBe("/audit");
    expect(within(by("audit_record")).getByText("aud-1")).toBeInTheDocument();

    for (const kind of ["aggregate_window", "future_kind"]) {
      expect(within(by(kind)).queryByRole("link")).not.toBeInTheDocument();
    }
    expect(within(by("aggregate_window")).getByText("win-1")).toBeInTheDocument();
    expect(within(by("future_kind")).getByText("fut-1")).toBeInTheDocument();
  });

  it("never requests interaction content", async () => {
    const { fetchImpl } = setup(
      DETAIL("viol-a"),
      detailResponder(violation("viol-a", { evidence: EVIDENCE })),
    );
    await screen.findAllByTestId("evidence-item");
    await screen.findByTestId("no-exceptions");
    for (const url of paths(fetchImpl)) {
      expect(url.pathname.startsWith(`${ROOT}/`)).toBe(true);
      expect(url.pathname).not.toMatch(/content|interactions/);
    }
  });

  it("lists the violation's exceptions with their review item link", async () => {
    const exception = {
      exception: {
        exception_id: "exc-1",
        status: "requested",
        review_item_id: "review-1",
        subject: { canonical_id: "s", entity_type: "model_deployment" },
      },
      etag: '"e"',
    };
    const { fetchImpl } = setup(
      DETAIL("viol-a"),
      detailResponder(violation("viol-a"), [exception]),
    );
    const item = await screen.findByTestId("exception-item");
    const href = new URL(within(item).getByRole("link").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/review/item");
    expect(href.searchParams.get("item_id")).toBe("review-1");
    const call = paths(fetchImpl).find((u) => u.pathname === `${ROOT}/exceptions`);
    expect(call?.searchParams.get("violation_id")).toBe("viol-a");
  });

  it("offers the request button only on open violations", async () => {
    setup(DETAIL("viol-a"), detailResponder(violation("viol-a", { status: "open" })));
    expect(await screen.findByTestId("request-exception-open")).toBeInTheDocument();
    cleanup();
    setup(DETAIL("viol-r"), detailResponder(violation("viol-r", { status: "resolved" })));
    await screen.findByTestId("violation-detail");
    expect(screen.queryByTestId("request-exception-open")).not.toBeInTheDocument();
  });

  it("renders links injected into the slot, and hides the section when empty", async () => {
    // PRP-109 fills the shipped slot with exactly one entry: the governance trail.
    expect(VIOLATION_LINKS).toHaveLength(1);
    expect(VIOLATION_LINKS[0]?.({ domainId: "d", violationId: "viol-a" }).href).toBe(
      "/governance/trail?violation_id=viol-a",
    );
    setup(DETAIL("viol-a"), detailResponder(violation("viol-a")), { links: [] });
    await screen.findByTestId("violation-detail");
    expect(screen.queryByTestId("related-links")).not.toBeInTheDocument();
    cleanup();

    setup(DETAIL("viol-a"), detailResponder(violation("viol-a")), {
      links: [
        (ctx) => ({
          label: "Governance trail",
          href: `/governance/trail?violation_id=${ctx.violationId}`,
        }),
      ],
    });
    const related = await screen.findByTestId("related-links");
    const link = within(related).getByRole("link", { name: "Governance trail" });
    expect(link).toHaveAttribute("href", "/governance/trail?violation_id=viol-a");
  });

  it("shows forbidden on 403 and unavailable on 503", async () => {
    setup(DETAIL("viol-a"), () => problem(403, "forbidden", "govpolicy_read_forbidden"));
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
    cleanup();
    setup(DETAIL("viol-a"), () => problem(503, "dependency_transient", "policy_store_unavailable"));
    expect(await screen.findByTestId("unavailable-state")).toBeInTheDocument();
  });

  it("shows not found on 404", async () => {
    setup(DETAIL("viol-x"), () => problem(404, "unexpected", "violation_not_found"));
    expect(await screen.findByTestId("violation-not-found")).toBeInTheDocument();
  });
});

describe("PRP-142 item 10: plain status, names and next steps", () => {
  const CANON = ["commercial", "e2e", "sandbox", "agent", "support-bot"].join(":");

  it("shows what happened and what state it is in, not the enum value", async () => {
    setup(LIST, listResponder);
    const rows = await screen.findAllByTestId("violation-row");
    expect(within(rows[0] as HTMLElement).getByText("Found, not yet resolved")).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).queryByText("Open")).toBeNull();
  });

  it("shows a resolved and an excepted violation in plain words", async () => {
    setup(LIST, () =>
      json({
        items: [
          view(violation("viol-r", { status: "resolved" })),
          view(violation("viol-x", { status: "excepted" })),
          view(violation("viol-s", { status: "superseded" })),
        ],
        next_cursor: null,
      }),
    );
    expect(await screen.findByText("Found, then resolved")).toBeInTheDocument();
    expect(screen.getByText("Found, covered by an approved exception")).toBeInTheDocument();
    expect(screen.getByText("Replaced by a newer finding")).toBeInTheDocument();
  });

  it("keeps the subject id inside the id slot and its link name exact", async () => {
    setup(LIST, () =>
      json({
        items: [
          view(violation("viol-c", { subject: { canonical_id: CANON, entity_type: "agent" } })),
        ],
        next_cursor: null,
      }),
    );
    const row = await screen.findByTestId("violation-row");
    expect(within(row).getByText("Support bot")).toBeInTheDocument();
    expect(row.querySelector('[data-slot="entity-id"]')?.textContent).toBe(CANON);
    expect(within(row).getByRole("link", { name: `Open violation ${CANON}` })).toBeInTheDocument();
    expect(canonicalIdsOutsideSlot(document.body)).toEqual([]);
  });

  it("the empty list points at the policies page", async () => {
    setup(LIST, () => json({ items: [], next_cursor: null }));
    const empty = await screen.findByTestId("empty-state");
    const href = new URL(within(empty).getByRole("link").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/governance/policies");
    expect(href.searchParams.get("domain_id")).toBe(DOMAIN);
  });

  it("shows a switched-off policy engine as Not enabled with the admin link", async () => {
    setup(LIST, () => problem(503, "capability_unavailable", "disabled_by_policy"));
    const off = await screen.findByTestId("engine-off");
    expect(within(off).getByText("Not enabled")).toBeInTheDocument();
    expect(within(off).getByRole("link").getAttribute("href")).toBe("/admin/system");
  });

  it("shows 403 as No access", async () => {
    setup(LIST, () => problem(403, "forbidden", "govpolicy_read_forbidden"));
    const denied = await screen.findByTestId("forbidden-state");
    expect(within(denied).getByText("No access")).toBeInTheDocument();
  });

  it("the detail page shows the plain status, an id slot and a next step for no exceptions", async () => {
    setup(
      DETAIL("viol-a"),
      detailResponder(
        violation("viol-a", { subject: { canonical_id: CANON, entity_type: "agent" } }),
      ),
    );
    const detail = await screen.findByTestId("violation-detail");
    expect(within(detail).getByText("Found, not yet resolved")).toBeInTheDocument();
    expect(detail.querySelector('[data-slot="entity-id"]')?.textContent).toBe(CANON);
    const none = await screen.findByTestId("no-exceptions");
    expect(within(none).getByText(VIOLATION_STRINGS.detail.noExceptionsNext)).toBeInTheDocument();
    expect(canonicalIdsOutsideSlot(document.body)).toEqual([]);
  });

  it("a missing violation links back to the list", async () => {
    setup(DETAIL("viol-gone"), () => problem(404, "not_found", "violation_not_found"));
    const missing = await screen.findByTestId("violation-not-found");
    const href = new URL(within(missing).getByRole("link").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/governance/violations");
  });
});
