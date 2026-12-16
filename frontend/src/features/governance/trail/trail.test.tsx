import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { VIOLATION_LINKS } from "../policy/violationLinks";
import { governanceTrailNavItems } from "./routes";
import { GOVERNANCE_TRAIL_API, trailHref } from "./paths";
import { canonicalIdsOutsideSlot } from "../shared/idSlotSupport";
import { sourceRefs, TrailPage } from "./TrailPage";
import { STRINGS } from "./strings";
import type { GovernanceTrail, TrailStep, TrailStepName } from "./types";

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

const VIOLATION = "11111111-1111-4111-8111-111111111111";
const DOMAIN = "commercial:test:domain:finance";
const ORDER: readonly TrailStepName[] = [
  "registered",
  "approved",
  "captured",
  "classified",
  "violation_opened",
  "notified",
  "fix_proposed",
  "fix_approved",
  "fix_verified",
  "violation_resolved",
];

function present(step: TrailStepName, refs: string[]): TrailStep {
  return {
    step,
    status: "present",
    at: "2026-12-01T09:00:00Z",
    audit_ids: ["00000000-0000-4000-8000-000000000001"],
    actor: "psn-test-actor",
    refs,
  };
}

function missing(step: TrailStepName): TrailStep {
  return { step, status: "missing", at: null, audit_ids: [], actor: null, refs: [] };
}

function trail(over: Partial<GovernanceTrail> = {}, gaps: Record<string, TrailStep> = {}) {
  const steps = ORDER.map(
    (s) => gaps[s] ?? present(s, [s === "fix_approved" ? "intent-1" : `ref-${s}`]),
  );
  return {
    violation_id: VIOLATION,
    domain_id: DOMAIN,
    steps,
    complete: true,
    chain_verified: true,
    truncated: false,
    ...over,
  } satisfies GovernanceTrail;
}

function problem(status: number, code: string): Response {
  return new Response(
    JSON.stringify({
      schema_version: "1.0.0",
      type: "https://neurosphere.invalid/problems/x",
      title: "Problem",
      status,
      detail: "x",
      instance: "/x",
      code,
      reason: "x",
      retryable: false,
      correlation_id: "corr-test-1",
    }),
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

function ok(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

function renderPage(search: string, respond: (url: URL) => Response): URL[] {
  const urls: URL[] = [];
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl: (input) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const url = new URL(raw);
      urls.push(url);
      return Promise.resolve(respond(url));
    },
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter initialEntries={[`/governance/trail${search}`]}>
        <TrailPage />
      </MemoryRouter>
    </QueryProvider>,
  );
  return urls;
}

describe("TrailPage", () => {
  it("shows the empty state and calls nothing without a violation id", () => {
    const urls = renderPage("", () => problem(500, "unexpected"));
    expect(screen.getByTestId("trail-empty")).toBeInTheDocument();
    expect(urls).toEqual([]);
  });

  it("renders ten steps in order with text status, actor and verified banners", async () => {
    const urls = renderPage(`?violation_id=${VIOLATION}`, () => ok(trail()));
    const rows = await screen.findAllByTestId("trail-step");
    expect(rows.map((r) => r.getAttribute("data-step"))).toEqual(ORDER);
    expect(urls[0]?.pathname).toBe(GOVERNANCE_TRAIL_API);
    expect(urls[0]?.searchParams.get("violation_id")).toBe(VIOLATION);
    expect(within(rows[0]!).getByText("Present")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("psn-test-actor")).toBeInTheDocument();
    expect(screen.getByTestId("trail-complete")).toBeInTheDocument();
    expect(screen.getByTestId("trail-chain-verified")).toBeInTheDocument();
    expect(screen.queryByTestId("trail-truncated")).toBeNull();
  });

  it("shows a missing step as missing and never fills it in", async () => {
    renderPage(`?violation_id=${VIOLATION}`, () =>
      ok(
        trail(
          { complete: false, chain_verified: false, truncated: true },
          {
            fix_proposed: missing("fix_proposed"),
            notified: { ...missing("notified"), status: "failed", at: "2026-12-01T09:05:00Z" },
          },
        ),
      ),
    );
    const rows = await screen.findAllByTestId("trail-step");
    const gap = rows[6]!;
    expect(gap).toHaveAttribute("data-status", "missing");
    expect(within(gap).getByText("Missing")).toBeInTheDocument();
    expect(within(gap).getByText(STRINGS.timeNone)).toBeInTheDocument();
    expect(within(gap).getByText(STRINGS.actorNone)).toBeInTheDocument();
    expect(within(gap).queryAllByRole("link")).toHaveLength(0);
    expect(within(rows[5]!).getByText("Failed")).toBeInTheDocument();
    expect(screen.getByTestId("trail-incomplete")).toHaveTextContent("1 of the ten steps");
    expect(screen.getByTestId("trail-chain-unverified")).toHaveTextContent(
      "hash chain check did not pass",
    );
    expect(screen.getByTestId("trail-truncated")).toBeInTheDocument();
  });

  it.each([
    [403, "forbidden", "forbidden-state"],
    [404, "not_found", "trail-not-found"],
    [422, "invalid_schema", "trail-invalid"],
    [503, "dependency_transient", "trail-unavailable"],
    [500, "unexpected", "trail-error"],
  ])("maps HTTP %i to its own state", async (status, code, testId) => {
    renderPage(`?violation_id=${VIOLATION}`, () => problem(status, code));
    expect(await screen.findByTestId(testId)).toBeInTheDocument();
    expect(screen.queryAllByTestId("trail-step")).toHaveLength(0);
  });
});

describe("sourceRefs", () => {
  const t = trail();
  const step = (name: TrailStepName, refs: string[]): TrailStep => present(name, refs);

  it("links each kind to the existing page", () => {
    expect(sourceRefs(step("approved", ["i1"]), t)[0]?.href).toBe("/actions/detail?intent_id=i1");
    expect(sourceRefs(step("captured", ["ix1"]), t)[0]?.href).toBe(
      `/interactions?domain_id=${encodeURIComponent(DOMAIN)}&interaction_id=ix1`,
    );
    expect(sourceRefs(step("registered", ["a:b"]), t)[0]?.href).toBe(
      `/catalog/entity?entity_id=${encodeURIComponent("a:b")}`,
    );
    expect(sourceRefs(step("notified", ["n1"]), t)[0]?.href).toBe("/admin/notifications");
    expect(sourceRefs(step("violation_opened", ["canon"]), t)[0]?.href).toBe(
      `/governance/violation?domain_id=${encodeURIComponent(DOMAIN)}&violation_id=${VIOLATION}`,
    );
  });

  it("links the intent of fix_approved and shows the decision id as text", () => {
    const refs = sourceRefs(step("fix_approved", ["i1", "d1"]), t);
    expect(refs[0]?.href).toBe("/actions/detail?intent_id=i1");
    expect(refs[1]).toEqual({ text: STRINGS.decision("d1"), href: null });
  });
});

describe("wiring", () => {
  it("adds one Governance trail link to the violation page slot", () => {
    expect(VIOLATION_LINKS).toHaveLength(1);
    expect(VIOLATION_LINKS[0]?.({ domainId: DOMAIN, violationId: VIOLATION })).toEqual({
      label: "Governance trail",
      href: trailHref(VIOLATION),
    });
    expect(trailHref(VIOLATION)).toBe(`/governance/trail?violation_id=${VIOLATION}`);
  });

  it("gates the nav entry on the derived audit.read permission", () => {
    expect(governanceTrailNavItems()).toEqual([
      { to: "/governance/trail", label: "Governance trail", permission: "audit.read" },
    ]);
  });
});

describe("PRP-142 item 10: ids stay readable, states are designed", () => {
  it("keeps every id inside the id slot", async () => {
    renderPage(`?violation_id=${VIOLATION}`, () => ok(trail()));
    await screen.findAllByTestId("trail-step");
    const slots = [...document.querySelectorAll('[data-slot="entity-id"]')].map(
      (n) => n.textContent,
    );
    expect(slots).toContain(VIOLATION);
    expect(slots).toContain(DOMAIN);
    expect(canonicalIdsOutsideSlot(document.body)).toEqual([]);
  });

  it("the empty state links to the violations list", () => {
    renderPage("", () => problem(500, "unexpected"));
    const empty = screen.getByTestId("trail-empty");
    expect(within(empty).getByRole("link").getAttribute("href")).toBe("/governance/violations");
  });

  it("shows 403 as No access and a switched-off plane as Not enabled with the admin link", async () => {
    renderPage(`?violation_id=${VIOLATION}`, () => problem(403, "forbidden"));
    const denied = await screen.findByTestId("forbidden-state");
    expect(within(denied).getByText("No access")).toBeInTheDocument();
    cleanup();
    renderPage(`?violation_id=${VIOLATION}`, () => problem(503, "dependency_transient"));
    const off = await screen.findByTestId("trail-unavailable");
    expect(within(off).getByText("Not enabled")).toBeInTheDocument();
    expect(within(off).getByRole("link").getAttribute("href")).toBe("/admin/system");
  });

  it("keeps the page top to one short sentence", async () => {
    renderPage(`?violation_id=${VIOLATION}`, () => ok(trail()));
    await screen.findAllByTestId("trail-step");
    const summary = document.querySelector('[data-slot="page-summary"]');
    expect((summary?.textContent ?? "").length).toBeLessThanOrEqual(160);
  });
});
