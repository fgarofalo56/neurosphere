import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { fakeFetch, problem, renderAdmin, stubResizeObserver } from "../shared/test-support";
import type { FakeReply, FakeRequest } from "../shared/test-support";
import { ADMIN_AREAS } from "../shared/areas";
import { LifecyclePage } from "./LifecyclePage";
import { holdFormValid, requestFormProblem } from "./forms";
import { ADMIN_LIFECYCLE_ROUTE } from "./paths";
import { LIFECYCLE_STRINGS, outcomeText } from "./strings";
import type { HoldView, LifecycleStatus, Outcome, RequestView, ResidencyReport } from "./types";

beforeAll(stubResizeObserver);
afterEach(cleanup);

const STATUS: LifecycleStatus = {
  mode: "dry_run",
  policy_status: "set",
  policy_problem: null,
  policy_version: "v1",
  queue_depth: 1,
  active_holds: 1,
};
const HOLD: HoldView = {
  hold_id: "hold-1",
  reason_code: "litigation",
  target_kind: "interaction",
  record_id: null,
  subject_ref: "abcdef012345",
  data_class: null,
  custodians: [],
  placed_at: "2026-12-20T09:00:00Z",
};
const BLOCKED: Outcome = {
  request_id: "req-1",
  action: "erase_subject",
  status: "queued",
  reason: "legal_hold",
  governing_rule: 4,
  blocked_by: 2,
  effect: "none",
  verified: false,
  dry_run: false,
};
const REQUEST: RequestView = {
  request_id: "req-1",
  action: "erase_subject",
  state: "queued",
  dry_run: false,
  requested_by: "p-1",
  submitted_at: "2026-12-20T09:00:00Z",
  updated_at: null,
  subject_ref: "abcdef012345",
  target_summary: null,
  outcome: BLOCKED,
};
const RESIDENCY: ResidencyReport = {
  policy: "enforced",
  approved_regions: ["eastus2"],
  invalid_entries: 0,
  domains: [
    {
      domain_id: "commercial:e2e:catalog:domain:finance",
      residency_region: "eastus2",
      within_policy: "true",
    },
    {
      domain_id: "commercial:e2e:catalog:domain:legacy",
      residency_region: "centralus",
      within_policy: "false",
    },
  ],
  content_store: { storage_account: "stnssynthetic", region: null, within_policy: "unknown" },
};

interface World {
  status: LifecycleStatus;
  holds: HoldView[];
  requests: RequestView[];
  accepted: { request_id: string; state: string; deduplicated: boolean };
}

function world(over: Partial<World> = {}): {
  w: World;
  handler: (r: FakeRequest) => FakeReply | undefined;
} {
  const w: World = {
    status: STATUS,
    holds: [HOLD],
    requests: [REQUEST],
    accepted: { request_id: "req-2", state: "done", deduplicated: false },
    ...over,
  };
  const handler = (req: FakeRequest): FakeReply | undefined => {
    const path = req.url.pathname;
    if (path === "/api/v1/lifecycle/status") return { body: w.status };
    if (path === "/api/v1/lifecycle/holds" && req.method === "GET") return { body: w.holds };
    if (path === "/api/v1/lifecycle/holds" && req.method === "POST") {
      w.holds = [...w.holds, { ...HOLD, hold_id: "hold-2" }];
      return { status: 201, body: { ...HOLD, hold_id: "hold-2" } };
    }
    if (path.startsWith("/api/v1/lifecycle/holds/") && req.method === "DELETE") {
      w.holds = [];
      // The API answers 204; a fetch Response cannot carry a body with it, so the fake answers 200.
      return { body: {} };
    }
    if (path === "/api/v1/lifecycle/requests" && req.method === "GET") return { body: w.requests };
    if (path === "/api/v1/lifecycle/requests" && req.method === "POST") {
      return { status: 202, body: w.accepted };
    }
    if (path === "/api/v1/admin/platform/residency") return { body: RESIDENCY };
    return undefined;
  };
  return { w, handler };
}

function dialog() {
  return within(screen.getByTestId("change-confirm-dialog"));
}
const confirm = (): HTMLElement =>
  dialog().getByRole("button", { name: "Confirm change", hidden: true });

describe("LifecyclePage banner and status", () => {
  it("says nothing is deleted while the worker is in dry run mode", async () => {
    const { handler } = world();
    const { impl } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    const banner = await screen.findByTestId("mode-banner");
    expect(banner.textContent).toContain("nothing is deleted");
    expect(screen.getByTestId("lifecycle-mode").getAttribute("data-mode")).toBe("dry_run");
    expect(screen.getByTestId("status-queue").textContent).toContain("1");
    expect(screen.getByTestId("status-holds").textContent).toContain("1");
    expect(screen.getByTestId("status-policy").textContent).toContain("version v1");
  });

  it("warns in execute mode that deletion cannot be undone", async () => {
    const { handler } = world({ status: { ...STATUS, mode: "execute" } });
    renderAdmin(<LifecyclePage />, fakeFetch(handler).impl);
    expect((await screen.findByTestId("mode-banner")).textContent).toContain("cannot be undone");
  });

  it("shows the forbidden state for a caller without the permission", async () => {
    const { impl } = fakeFetch(() => problem(403, "forbidden", "permission_missing"));
    renderAdmin(<LifecyclePage />, impl);
    expect(await screen.findByTestId("forbidden-state")).toBeTruthy();
    expect(screen.queryByTestId("hold-row")).toBeNull();
  });

  it("shows a retryable outage, not an empty list, when the status read fails", async () => {
    const { impl } = fakeFetch(() => ({ status: 503, body: { detail: "down" } }));
    renderAdmin(<LifecyclePage />, impl);
    expect(await screen.findByTestId("unavailable-state")).toBeTruthy();
  });
});

describe("holds", () => {
  it("lists holds with the subject digest only", async () => {
    renderAdmin(<LifecyclePage />, fakeFetch(world().handler).impl);
    const row = await screen.findByTestId("hold-row");
    expect(row.textContent).toContain("abcdef012345");
    expect(row.textContent).toContain("interaction");
  });

  it("refuses a hold with no selector on the client and sends nothing", async () => {
    const { handler } = world();
    const { impl, calls } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: "Place hold" }));
    await userEvent.type(dialog().getByLabelText(/Reason code/), "litigation");
    expect(screen.getByTestId("hold-no-selector")).toBeTruthy();
    expect(confirm().hasAttribute("disabled")).toBe(true);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(
      holdFormValid({
        reasonCode: "litigation",
        targetKind: "",
        recordId: "",
        subjectId: "",
        dataClass: "",
      }),
    ).toBe(false);
  });

  it("shows the exact selectors and the effect, then reads the hold back", async () => {
    const { handler } = world();
    const { impl, calls } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: "Place hold" }));
    await userEvent.type(dialog().getByLabelText(/Reason code/), "litigation");
    await userEvent.type(dialog().getByLabelText("Data class"), "interaction_content");
    const diff = dialog().getByTestId("change-diff");
    expect(diff.textContent).toContain("interaction_content");
    expect(diff.textContent).toContain("Blocks deletion and expiry of matching records");
    await userEvent.click(confirm());
    expect(await screen.findByTestId("holds-done")).toBeTruthy();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({ reason_code: "litigation", data_class: "interaction_content" });
    await waitFor(() => expect(screen.getAllByTestId("hold-row")).toHaveLength(2));
  });

  it("needs a typed confirmation before a hold is released", async () => {
    const { handler } = world();
    const { impl, calls } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: "Release hold-1" }));
    expect(confirm().hasAttribute("disabled")).toBe(true);
    await userEvent.type(dialog().getByLabelText(/Type RELEASE/), "RELEASE");
    await userEvent.click(confirm());
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    expect(await screen.findByTestId("holds-empty")).toBeTruthy();
  });
});

describe("requests", () => {
  it("lists outcomes in plain words with the digest and never a subject id", async () => {
    renderAdmin(<LifecyclePage />, fakeFetch(world().handler).impl);
    const row = await screen.findByTestId("request-row");
    const text = row.textContent ?? "";
    expect(text).toContain("abcdef012345");
    expect(text).toContain("blocked by a legal hold");
    expect(text).toContain("No change was made");
    expect(text).not.toMatch(/deleted/i);
  });

  it("never describes pseudonymization as deletion", () => {
    const text = outcomeText({
      ...BLOCKED,
      action: "pseudonymize",
      status: "completed",
      blocked_by: null,
      effect: "pseudonymized",
      verified: true,
    });
    expect(text).toContain("Identifying fields were removed");
    expect(text).not.toMatch(/deleted/i);
    expect(LIFECYCLE_STRINGS.effects.pseudonymized).not.toMatch(/delet/i);
  });

  it("submits a dry run by default with no typed confirmation", async () => {
    const { handler } = world();
    const { impl, calls } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    const dry = dialog().getByLabelText(/Dry run/) as HTMLInputElement;
    expect(dry.checked).toBe(true);
    expect(dialog().queryByTestId("typed-confirmation")).toBeNull();
    await userEvent.type(dialog().getByLabelText(/Subject id/), "synthetic-subject");
    await userEvent.click(confirm());
    const result = await screen.findByTestId("request-result");
    expect(result.textContent).toContain("Request recorded");
    expect(result.textContent).toContain("nothing is deleted");
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({
      action: "erase_subject",
      dry_run: true,
      subject_id: "synthetic-subject",
    });
  });

  it("needs the action typed before a real request can be confirmed", async () => {
    const { handler } = world();
    const { impl, calls } = fakeFetch(handler);
    renderAdmin(<LifecyclePage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    await userEvent.type(dialog().getByLabelText(/Subject id/), "synthetic-subject");
    await userEvent.click(dialog().getByLabelText(/Dry run/));
    expect(dialog().getByText(/Deletion cannot be undone/)).toBeTruthy();
    expect(confirm().hasAttribute("disabled")).toBe(true);
    await userEvent.type(dialog().getByTestId("typed-confirmation"), "erase_subject");
    await userEvent.click(confirm());
    await screen.findByTestId("request-result");
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ dry_run: false });
  });

  it("shows the deduplicated flag", async () => {
    const { handler } = world({
      accepted: { request_id: "req-1", state: "queued", deduplicated: true },
    });
    renderAdmin(<LifecyclePage />, fakeFetch(handler).impl);
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    await userEvent.type(dialog().getByLabelText(/Subject id/), "synthetic-subject");
    await userEvent.click(confirm());
    expect((await screen.findByTestId("request-result")).textContent).toContain(
      "identical request is already waiting",
    );
  });

  it("validates the target fields for a record request", () => {
    const base = {
      action: "delete" as const,
      targetKind: "",
      container: "",
      recordId: "",
      subjectId: "",
      dryRun: true,
    };
    expect(requestFormProblem(base)).toBe("needTarget");
    expect(
      requestFormProblem({ ...base, targetKind: "catalog", container: "c", recordId: "r" }),
    ).toBeNull();
    expect(requestFormProblem({ ...base, action: "erase_subject" })).toBe("needSubject");
  });
});

describe("residency card", () => {
  it("is read only and marks domains inside and outside the approved list", async () => {
    renderAdmin(<LifecyclePage />, fakeFetch(world().handler).impl);
    const rows = await screen.findAllByTestId("residency-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]?.textContent).toContain("Yes");
    expect(rows[1]?.textContent).toContain("No");
    expect(screen.getByTestId("residency-content-store").textContent).toContain("Not known");
    expect(screen.getByTestId("residency-card").querySelector("button")).toBeNull();
  });

  it("keeps its own forbidden state when only the report is denied", async () => {
    const { handler } = world();
    const { impl } = fakeFetch((req) =>
      req.url.pathname === "/api/v1/admin/platform/residency"
        ? problem(403, "forbidden", "permission_missing")
        : handler(req),
    );
    renderAdmin(<LifecyclePage />, impl);
    expect(await screen.findByTestId("residency-forbidden-state")).toBeTruthy();
    expect(await screen.findByTestId("hold-row")).toBeTruthy();
  });
});

describe("navigation", () => {
  it("is listed in the admin areas", () => {
    expect(ADMIN_AREAS.some((a) => a.to === `/${ADMIN_LIFECYCLE_ROUTE}`)).toBe(true);
  });
  it("uses a one-sentence page summary", () => {
    expect(LIFECYCLE_STRINGS.summary.length).toBeLessThanOrEqual(160);
    expect(LIFECYCLE_STRINGS.summary).not.toMatch(/[.!?]\s+\S/);
  });
  it("makes no compliance claim in its strings", () => {
    expect(JSON.stringify(LIFECYCLE_STRINGS)).not.toMatch(
      /compliant|compliance|certified|FIPS|FedRAMP|adequa/i,
    );
  });
});
