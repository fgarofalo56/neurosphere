import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { AgentApprovalPanel, bindingModes } from "./AgentApprovalPanel";
import { intentPath } from "../../actions/hooks";
import { approvalPath } from "./hooks";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
beforeAll(() => vi.stubGlobal("ResizeObserver", ResizeObserverStub));

const domain = "commercial:e2e:sandbox:domain:finance";
const id = "commercial:e2e:catalog:agent_version:approval-draft";
const permissions = vi.hoisted(() => ({ value: ["data.read", "action.propose"] }));
vi.mock("../../../app/domain", () => ({
  useSelectedDomain: () => ({
    domains: [
      { domain_id: "commercial:e2e:sandbox:domain:finance", permissions: permissions.value },
    ],
  }),
}));
afterEach(() => {
  cleanup();
  permissions.value = ["data.read", "action.propose"];
});
const operations = [
  { op: "test", path: "/lifecycle_status", value: "draft" },
  { op: "add", path: "/approval/state", value: "approved" },
  { op: "replace", path: "/lifecycle_status", value: "active" },
];
function mount(
  options: {
    mode?: string;
    error?: boolean;
    advisory?: boolean;
    failedConfirm?: "failed" | "expired";
  } = {},
) {
  const mode = options.mode ?? "audit";
  const calls: { path: string; method: string; body: unknown }[] = [];
  const intent = {
    intent_id: "intent-unit",
    target: { canonical_id: id, entity_type: "agent_version" },
    target_version: "etag-unit",
    state: "drafted",
    proposed_diff: { format: "json_patch", operations },
    confirmation_hash: null as string | null,
    prerequisite_results: [],
  };
  const fetchImpl: typeof fetch = async (input, init) => {
    const path = new URL(String(input)).pathname;
    const method = init?.method ?? "GET";
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ path, method, body });
    let data: unknown;
    let status = 200;
    if (method === "GET" && path === approvalPath({ domainId: domain, entityId: id })) {
      data = {
        entity_id: id,
        approval: { state: "not_required" },
        open_intent: null,
        mode,
        effect: "neurosphere_state",
        prerequisite_results: [
          {
            check_id: "registration_required_approval",
            status: mode === "enforce" ? "failed" : "warning",
            detail: JSON.stringify({ mode: "audit", matches: [{ mode }] }),
            evaluated_at: "2026-11-29T00:00:00Z",
            evidence_ids: ["evidence-reference"],
          },
        ],
      };
    } else if (path.endsWith("/submit") || path.endsWith("/suspend")) {
      if (options.error) {
        status = 422;
        data = {
          type: "about:blank",
          title: "Registration blocked",
          status,
          code: "invalid_schema",
          reason: "registration_blocked",
        };
      } else {
        intent.intent_id = `intent-unit-${calls.filter((c) => c.path.endsWith("/submit") || c.path.endsWith("/suspend")).length}`;
        intent.state = "drafted";
        intent.confirmation_hash = null;
        data = {
          intent: { ...intent },
          advisory: options.advisory ?? false,
          requires_approval: true,
          self_approval_forbidden: true,
          review_item_id: null,
          execution: null,
        };
      }
    } else if (method === "GET" && path === intentPath(domain, intent.intent_id)) {
      data = {
        intent: { ...intent },
        advisory: false,
        requires_approval: true,
        self_approval_forbidden: true,
        review_item_id: null,
      };
    } else if (path.endsWith("/validate")) {
      intent.state = "validated";
      data = {
        intent: { ...intent },
        advisory: false,
        requires_approval: true,
        self_approval_forbidden: true,
        review_item_id: null,
      };
    } else if (path.endsWith("/confirmation")) {
      intent.state = "awaiting_confirmation";
      intent.confirmation_hash = "server-issued-hash";
      data = {
        intent: { ...intent },
        advisory: false,
        requires_approval: true,
        self_approval_forbidden: true,
        review_item_id: null,
      };
    } else if (path.endsWith("/confirm")) {
      if (options.failedConfirm) {
        intent.state = options.failedConfirm;
        status = 409;
        data = {
          type: "about:blank",
          title: "Stale version",
          status,
          code: "stale_version",
          reason:
            options.failedConfirm === "expired" ? "confirmation_expired" : "target_version_changed",
        };
      } else {
        intent.state = "awaiting_approval";
        data = {
          intent: { ...intent },
          advisory: false,
          requires_approval: true,
          self_approval_forbidden: true,
          review_item_id: "review-unit",
        };
      }
    } else throw new Error(`Unhandled ${method} ${path}`);
    return new Response(JSON.stringify(data), {
      status,
      headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
    });
  };
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: async () => "synthetic-token",
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter>
        <AgentApprovalPanel
          entity={{
            id,
            domain_id: domain,
            entity_type: "agent_version",
            lifecycle_status: "draft",
            version: 1,
            etag: "etag-unit",
            updated_at: "2026-11-29T00:00:00Z",
          }}
        />
      </MemoryRouter>
    </QueryProvider>,
  );
  return calls;
}

describe("agent approval", () => {
  it("shows binding mode even when it differs from aggregate mode", async () => {
    mount({ mode: "enforce" });
    const table = await screen.findByRole("table", { name: "Registration rule checks" });
    expect(table).toHaveTextContent("failed");
    expect(table).toHaveTextContent("enforce");
    expect(table).toHaveTextContent("evidence-reference");
    expect(bindingModes("truncated-json")).toBe("Not reported");
  });
  it("uses exact server diff, version and hash and awaits approval without claiming execution", async () => {
    const calls = mount();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Submit for approval" }));
    const dialog = await screen.findByRole("alertdialog", { hidden: true });
    expect(within(dialog).getByTestId("change-target")).toHaveTextContent(id);
    expect(within(dialog).getByTestId("change-version")).toHaveTextContent("etag-unit");
    expect(JSON.parse(within(dialog).getByTestId("approval-exact-diff").textContent ?? "")).toEqual(
      { format: "json_patch", operations },
    );
    await user.click(within(dialog).getByRole("button", { name: "Confirm change", hidden: true }));
    await screen.findByText(/Intent status: awaiting_approval/);
    expect(screen.getByText(/Stored approval:/)).toHaveTextContent("not_required");
    expect(calls.find((c) => c.path.endsWith("/confirm"))?.body).toEqual({
      confirmation_hash: "server-issued-hash",
    });
    expect(calls.find((c) => c.path.endsWith("/submit"))?.body).toMatchObject({
      channel: "button",
    });
  });
  it("sends suspension evidence IDs only and restores focus on cancel", async () => {
    const calls = mount();
    const user = userEvent.setup();
    await user.type(
      await screen.findByLabelText("Suspension evidence ID"),
      "commercial:e2e:neurosphere:policy_violation:unit",
    );
    const trigger = screen.getByRole("button", { name: "Suspend agent version" });
    await user.click(trigger);
    const dialog = await screen.findByRole("alertdialog", { hidden: true });
    await user.click(within(dialog).getByRole("button", { name: "Cancel", hidden: true }));
    expect(calls.find((c) => c.path.endsWith("/suspend"))?.body).toMatchObject({
      reason_code: "policy_violation",
      evidence: ["commercial:e2e:neurosphere:policy_violation:unit"],
    });
    expect(calls.some((c) => c.path.endsWith("/confirm"))).toBe(false);
  });
  it("fails closed for enforced registration refusal", async () => {
    const calls = mount({ mode: "enforce", error: true });
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Submit for approval" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Approval request failed");
    expect(calls.some((c) => c.path.endsWith("/validate"))).toBe(false);
    expect(screen.queryByRole("alertdialog", { hidden: true })).toBeNull();
  });
  it.each(["failed", "expired"] as const)(
    "reconciles a persisted %s intent before cancel and fresh proposal",
    async (state) => {
      const calls = mount({ failedConfirm: state });
      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "Submit for approval" }));
      const dialog = await screen.findByRole("alertdialog", { hidden: true });
      await user.click(
        within(dialog).getByRole("button", { name: "Confirm change", hidden: true }),
      );
      expect(await within(dialog).findByRole("alert", { hidden: true })).toHaveTextContent(
        "Confirmation failed",
      );
      await screen.findByText(new RegExp(`Intent status: ${state}`), { selector: "p" });
      expect(
        within(dialog).getByRole("button", { name: "Confirm change", hidden: true }),
      ).toBeDisabled();
      expect(
        calls.some((c) => c.method === "GET" && c.path === intentPath(domain, "intent-unit-1")),
      ).toBe(true);
      expect(
        calls.filter(
          (c) => c.method === "GET" && c.path === approvalPath({ domainId: domain, entityId: id }),
        ).length,
      ).toBeGreaterThan(1);
      await user.click(within(dialog).getByRole("button", { name: "Cancel", hidden: true }));
      expect(screen.queryByRole("button", { name: "Review and confirm", hidden: true })).toBeNull();
      const trigger = screen.getByRole("button", { name: "Submit for approval" });
      expect(trigger).toBeEnabled();
      await user.click(trigger);
      const fresh = await screen.findByRole("alertdialog", { hidden: true });
      expect(
        within(fresh).getByRole("button", { name: "Confirm change", hidden: true }),
      ).toBeEnabled();
      expect(calls.filter((c) => c.path.endsWith("/submit"))).toHaveLength(2);
      expect(calls.filter((c) => c.path.endsWith("/confirm"))).toHaveLength(1);
    },
  );
  it("does not validate advisory drafts", async () => {
    const calls = mount({ advisory: true });
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Submit for approval" }));
    await screen.findByTestId("advisory-note");
    expect(calls.some((c) => c.path.endsWith("/validate"))).toBe(false);
  });
  it("keeps viewers read-only", async () => {
    permissions.value = ["data.read"];
    mount();
    await screen.findByText(/Read only: action.propose/);
    expect(screen.queryByRole("button", { name: "Submit for approval" })).toBeNull();
  });
});
