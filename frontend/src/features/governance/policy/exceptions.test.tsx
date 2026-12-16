import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api";
import { canonicalIdsOutsideSlot } from "../shared/idSlotSupport";
import { ExceptionsPage } from "./ExceptionsPage";
import { ViolationPage } from "./ViolationPage";
import {
  EXCEPTION_MAX_DAYS,
  JUSTIFICATION_MAX,
  REASON_CODES,
  VIOLATION_STRINGS,
} from "./violationStrings";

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
const ROOT = `/api/v1/governance/policy/domains/${D}`;
const DETAIL = `/governance/violation?domain_id=${D}&violation_id=viol-a`;
const LIST = `/governance/exceptions?domain_id=${D}`;
const R = VIOLATION_STRINGS.request;

const VIOLATION = {
  violation: {
    schema_version: "1.0.0",
    violation_id: "viol-a",
    cloud: "commercial",
    customer_id: "e2e",
    domain_id: DOMAIN,
    policy_id: "pol-a",
    policy_version: 2,
    rule_id: "rule-model",
    rule_kind: "model_allow_list",
    severity: "high",
    subject: { canonical_id: "subject-a", entity_type: "model_deployment" },
    status: "open",
    dedup_key: "dedup-a",
    first_seen_at: "2026-11-05T08:00:00Z",
    last_seen_at: "2026-11-09T12:00:00Z",
    occurrence_count: 4,
    evidence: [],
    exception_id: null,
    resolution: null,
    correlation_id: "corr-a",
    evaluator_version: "eval-1",
  },
  etag: '"e1"',
};

function exceptionView(id: string, over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    exception: {
      schema_version: "1.0.0",
      exception_id: id,
      cloud: "commercial",
      customer_id: "e2e",
      domain_id: DOMAIN,
      policy_id: "pol-a",
      rule_id: "rule-model",
      subject: { canonical_id: `subject-${id}`, entity_type: "model_deployment" },
      violation_id: "viol-a",
      status: "requested",
      reason_code: "business_continuity",
      requested_by: `requester-${id}`,
      requested_at: "2026-11-09T09:00:00Z",
      review_item_id: `review-${id}`,
      decided_by: null,
      decided_at: null,
      expires_at: "2027-01-15T00:00:00Z",
      audit_id: null,
      ...over,
    },
    etag: '"e"',
  };
}

function problem(status: number, code: string, reason: string, detail?: string): Response {
  return new Response(
    JSON.stringify({
      schema_version: "1.0.0",
      type: "https://neurosphere.invalid/problems/x",
      title: code,
      status,
      ...(detail === undefined ? {} : { detail }),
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

interface Post {
  readonly url: URL;
  readonly body: Record<string, unknown>;
}

function setup(path: string, onPost: (post: Post) => Response, listItems: unknown[] = []) {
  const posts: Post[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input));
    if ((init?.method ?? "GET") === "POST") {
      const post = { url, body: JSON.parse(String(init?.body)) as Record<string, unknown> };
      posts.push(post);
      return Promise.resolve(onPost(post));
    }
    if (url.pathname === `${ROOT}/violations/viol-a`) return Promise.resolve(json(VIOLATION));
    if (url.pathname === `${ROOT}/exceptions`) {
      return Promise.resolve(json({ items: listItems, next_cursor: null }));
    }
    return Promise.resolve(json({ items: [], next_cursor: null }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    [
      { path: "/governance/violation", element: <ViolationPage /> },
      { path: "/governance/exceptions", element: <ExceptionsPage /> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return { fetchImpl, posts };
}

function utcDay(offset: number): string {
  const now = new Date();
  const base = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return new Date(base + offset * 86_400_000).toISOString().slice(0, 10);
}

async function openDialog(user: ReturnType<typeof userEvent.setup>): Promise<HTMLElement> {
  await user.click(await screen.findByTestId("request-exception-open"));
  return screen.findByRole("dialog", { hidden: true });
}

async function fill(
  user: ReturnType<typeof userEvent.setup>,
  dialog: HTMLElement,
  over: { reason?: string; text?: string; expiry?: string } = {},
): Promise<void> {
  const q = within(dialog);
  await user.selectOptions(q.getByLabelText(new RegExp(R.reason)), over.reason ?? "other");
  const box = q.getByLabelText(new RegExp(R.justification));
  await user.click(box);
  await user.paste(over.text ?? "Synthetic justification for the test.");
  fireEvent.change(q.getByLabelText(new RegExp(R.expiry)), {
    target: { value: over.expiry ?? utcDay(30) },
  });
}

async function submit(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  await user.click(within(dialog).getByTestId("exception-submit"));
}

describe("exception request dialog", () => {
  it("posts the request and shows the review item link on 201", async () => {
    const user = userEvent.setup();
    const expiry = utcDay(30);
    const { posts } = setup(DETAIL, () =>
      json(
        {
          ...exceptionView("exc-new"),
          review_item_id: "review-new",
        },
        201,
      ),
    );
    const dialog = await openDialog(user);
    await fill(user, dialog, { reason: "business_continuity", expiry });
    await submit(user, dialog);
    const done = await within(dialog).findByTestId("exception-requested");
    const link = within(done).getByRole("link");
    const href = new URL(link.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/review/item");
    expect(href.searchParams.get("item_id")).toBe("review-new");
    expect(posts).toHaveLength(1);
    expect(posts[0]?.url.pathname).toBe(`${ROOT}/violations/viol-a/exception-requests`);
    expect(posts[0]?.body).toEqual({
      justification_code: "business_continuity",
      justification_text: "Synthetic justification for the test.",
      expires_at: `${expiry}T00:00:00Z`,
    });
  });

  it("offers reason codes that satisfy the server pattern", () => {
    for (const r of REASON_CODES) expect(r.code).toMatch(/^[a-z][a-z0-9_]{0,63}$/);
  });

  it("shows the server message verbatim on 409 violation_not_open", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () =>
      problem(409, "stale_version", "violation_not_open", "The violation is not open."),
    );
    const dialog = await openDialog(user);
    await fill(user, dialog);
    await submit(user, dialog);
    const refused = await within(dialog).findByTestId("exception-refused");
    expect(refused).toHaveTextContent("The violation is not open.");
  });

  it("shows the server message on 422 invalid_exception_expiry", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () =>
      problem(
        422,
        "invalid_schema",
        "invalid_exception_expiry",
        "The expiry must be after now and at most 30 days ahead.",
      ),
    );
    const dialog = await openDialog(user);
    await fill(user, dialog);
    await submit(user, dialog);
    expect(await within(dialog).findByTestId("exception-refused")).toHaveTextContent(
      "at most 30 days ahead",
    );
  });

  it("shows the server message on 422 invalid_justification", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () =>
      problem(422, "invalid_schema", "invalid_justification", "1 to 1000 characters."),
    );
    const dialog = await openDialog(user);
    await fill(user, dialog);
    await submit(user, dialog);
    expect(await within(dialog).findByTestId("exception-refused")).toHaveTextContent(
      "1 to 1000 characters.",
    );
  });

  it("shows a self-review or role refusal on 403 as the server worded it", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () =>
      problem(403, "forbidden", "exception_request_forbidden", "You cannot request this."),
    );
    const dialog = await openDialog(user);
    await fill(user, dialog);
    await submit(user, dialog);
    expect(await within(dialog).findByTestId("exception-refused")).toHaveTextContent(
      "You cannot request this.",
    );
  });

  it("falls back to the reason when the problem has no detail", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () => problem(409, "stale_version", "violation_not_open"));
    const dialog = await openDialog(user);
    await fill(user, dialog);
    await submit(user, dialog);
    expect(await within(dialog).findByTestId("exception-refused")).toHaveTextContent(
      "violation_not_open",
    );
  });

  it("blocks an expiry beyond the maximum without calling the server", async () => {
    const user = userEvent.setup();
    const { posts } = setup(DETAIL, () => json(exceptionView("x"), 201));
    const dialog = await openDialog(user);
    await fill(user, dialog, { expiry: utcDay(EXCEPTION_MAX_DAYS + 5) });
    await submit(user, dialog);
    expect(
      await within(dialog).findByText(VIOLATION_STRINGS.request.expiryTooLate(EXCEPTION_MAX_DAYS)),
    ).toBeInTheDocument();
    expect(posts).toHaveLength(0);
  });

  it("blocks a past expiry, an empty form and an over-long justification", async () => {
    const user = userEvent.setup();
    const { posts } = setup(DETAIL, () => json(exceptionView("x"), 201));
    const dialog = await openDialog(user);
    await submit(user, dialog);
    expect(await within(dialog).findByText(R.reasonRequired)).toBeInTheDocument();
    expect(within(dialog).getByText(R.justificationRequired)).toBeInTheDocument();
    expect(within(dialog).getByText(R.expiryRequired)).toBeInTheDocument();

    await fill(user, dialog, { expiry: utcDay(-1), text: "x".repeat(JUSTIFICATION_MAX + 1) });
    await submit(user, dialog);
    expect(await within(dialog).findByText(R.expiryPast)).toBeInTheDocument();
    expect(within(dialog).getByText(R.justificationTooLong)).toBeInTheDocument();
    expect(posts).toHaveLength(0);
  });

  it("shows a live character counter bounded at the server maximum", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () => json(exceptionView("x"), 201));
    const dialog = await openDialog(user);
    expect(within(dialog).getByText(R.counter(0))).toBeInTheDocument();
    await user.click(within(dialog).getByLabelText(new RegExp(R.justification)));
    await user.paste("abcde");
    expect(within(dialog).getByText(R.counter(5))).toBeInTheDocument();
    expect(R.counter(5)).toContain(String(JUSTIFICATION_MAX));
  });

  it("labels every field and titles the dialog", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () => json(exceptionView("x"), 201));
    const dialog = await openDialog(user);
    expect(within(dialog).getByText(R.title)).toBeInTheDocument();
    for (const label of [R.reason, R.justification, R.expiry]) {
      expect(within(dialog).getByLabelText(new RegExp(label))).toBeInTheDocument();
    }
  });

  it("offers no approve, reject or decide control", async () => {
    const user = userEvent.setup();
    setup(DETAIL, () => json(exceptionView("x"), 201), [exceptionView("exc-1")]);
    await screen.findByTestId("exception-item");
    const dialog = await openDialog(user);
    expect(
      screen.queryAllByRole("button", { name: /approve|reject|decide|revoke/i, hidden: true }),
    ).toHaveLength(0);
    const names = within(dialog)
      .getAllByRole("button", { hidden: true })
      .map((b) => b.textContent);
    expect(names).toEqual(expect.arrayContaining([R.submit, R.cancel]));
    expect(names).toHaveLength(2);
  });
});

describe("exceptions page", () => {
  const ITEMS = [
    exceptionView("exc-1"),
    exceptionView("exc-2", { status: "approved", review_item_id: null }),
  ];

  it("lists status, subject, rule, requester, expiry and review item", async () => {
    const { fetchImpl } = setup(LIST, () => json({}), ITEMS);
    const rows = await screen.findAllByTestId("exception-row");
    expect(rows).toHaveLength(2);
    expect(screen.getByRole("table", { name: VIOLATION_STRINGS.exceptions.heading })).toBeVisible();
    const first = within(rows[0] as HTMLElement);
    expect(first.getByText("Requested")).toBeInTheDocument();
    expect(first.getByText("subject-exc-1")).toBeInTheDocument();
    expect(first.getByText("rule-model")).toBeInTheDocument();
    expect(first.getByText("requester-exc-1")).toBeInTheDocument();
    const href = new URL(first.getByRole("link").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/review/item");
    expect(href.searchParams.get("item_id")).toBe("review-exc-1");
    expect(within(rows[1] as HTMLElement).getByText("none")).toBeInTheDocument();
    expect(new URL(String(fetchImpl.mock.calls[0]?.[0])).pathname).toBe(`${ROOT}/exceptions`);
  });

  it("filters by status on the server", async () => {
    const user = userEvent.setup();
    const { fetchImpl } = setup(LIST, () => json({}), ITEMS);
    await screen.findAllByTestId("exception-row");
    await user.selectOptions(
      screen.getByLabelText(VIOLATION_STRINGS.exceptions.status),
      "approved",
    );
    await waitFor(() => {
      const last = new URL(String(fetchImpl.mock.calls.at(-1)?.[0]));
      expect(last.searchParams.get("status")).toBe("approved");
    });
  });

  it("has no approve, reject or decide control", async () => {
    setup(LIST, () => json({}), ITEMS);
    await screen.findAllByTestId("exception-row");
    expect(screen.queryAllByRole("button", { name: /approve|reject|decide|revoke/i })).toHaveLength(
      0,
    );
  });

  it("shows empty, forbidden and unavailable states", async () => {
    setup(LIST, () => json({}), []);
    expect(await screen.findByText(VIOLATION_STRINGS.exceptions.empty)).toBeInTheDocument();
    cleanup();

    const forbidden = vi.fn<typeof fetch>(() =>
      Promise.resolve(problem(403, "forbidden", "govpolicy_read_forbidden")),
    );
    renderWithFetch(forbidden);
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
    cleanup();

    const down = vi.fn<typeof fetch>(() =>
      Promise.resolve(problem(503, "dependency_transient", "policy_store_unavailable")),
    );
    renderWithFetch(down);
    expect(await screen.findByTestId("unavailable-state")).toBeInTheDocument();
  });
});

function renderWithFetch(fetchImpl: typeof fetch): void {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(
    [{ path: "/governance/exceptions", element: <ExceptionsPage /> }],
    { initialEntries: [LIST] },
  );
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
}

describe("PRP-142 item 10: names and next steps on the exceptions list", () => {
  const CANON = ["commercial", "e2e", "sandbox", "agent", "support-bot"].join(":");

  it("shows the subject by name with its exact id inside the id slot", async () => {
    setup(LIST, () => json({}), [
      exceptionView("exc-1", { subject: { canonical_id: CANON, entity_type: "agent" } }),
    ]);
    const row = await screen.findByTestId("exception-row");
    expect(within(row).getByText("Support bot")).toBeInTheDocument();
    expect(row.querySelector('[data-slot="entity-id"]')?.textContent).toBe(CANON);
    expect(canonicalIdsOutsideSlot(document.body)).toEqual([]);
  });

  it("an empty list points at the violations an exception could cover", async () => {
    setup(LIST, () => json({}), []);
    const empty = await screen.findByTestId("empty-state");
    const href = new URL(within(empty).getByRole("link").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/governance/violations");
    expect(href.searchParams.get("domain_id")).toBe(DOMAIN);
  });
});
