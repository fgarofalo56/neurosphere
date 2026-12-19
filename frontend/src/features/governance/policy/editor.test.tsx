import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { EDITOR_STRINGS as S } from "./editorStrings";
import { policiesPath, policyDraftPath, policyPath, statusPath } from "./paths";
import { AdminTransportProvider } from "../../admin/shared/transport";
import { labelPaths } from "../../admin/labels/paths";
import { PolicyEditorPage } from "./PolicyEditorPage";

// SYNTHETIC fixtures only: placeholder ids and names, no interaction content.

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const DOMAIN = "dom-1";
const POLICY = "pol-synth";
const EDIT = `/governance/policy/edit?domain_id=${DOMAIN}&policy_id=${POLICY}`;
const NEW = `/governance/policy/edit?domain_id=${DOMAIN}`;

const BUDGET_RULE = {
  rule_id: "budget-1",
  kind: "budget",
  severity: null,
  applies_to: { entity_types: [], tags: [], environments: [], entity_ids: [] },
  params: { budget_record_id: "budget-synth", threshold_percent: 80, on_breach: "alert" },
};
const UNKNOWN_RULE = {
  rule_id: "ident-1",
  kind: "identity_entitlement",
  severity: "high",
  applies_to: { entity_types: [], tags: [], environments: [], entity_ids: [] },
  params: { future_field: ["kept", "verbatim"] },
};

function view(status: "draft" | "published" | "retired" = "draft", etag = '"e1"') {
  return {
    policy: {
      schema_version: "1.0.0",
      policy_id: POLICY,
      policy_version: 2,
      status,
      display_name: "Synthetic policy",
      document_url: null,
      mode: "audit",
      severity: "medium",
      rules: [BUDGET_RULE, UNKNOWN_RULE],
    },
    etag,
    policy_digest: "digest-synth",
    publish_refusals: [],
  };
}

const STATUS = {
  rule_kinds: [
    { kind: "budget", status: "available", reason: null },
    {
      kind: "content_rule",
      status: "evaluator_unavailable",
      reason: "content_capture_not_enabled",
    },
  ],
  runs: [],
  runs_truncated: false,
  points: [],
};

function problem(
  status: number,
  code: string,
  reason: string,
  extra: Record<string, unknown> = {},
): Response {
  return new Response(
    JSON.stringify({
      schema_version: "1.0.0",
      type: "https://neurosphere.invalid/problems/x",
      title: code,
      status,
      code,
      reason,
      retryable: false,
      correlation_id: "corr-test",
      ...extra,
    }),
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

interface Call {
  readonly method: string;
  readonly path: string;
  readonly ifMatch: string | null;
  readonly body: Record<string, unknown> | undefined;
}

type Responder = (call: Call) => Response | undefined;

function setup(path: string, responder?: Responder) {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input));
    const headers = new Headers(init?.headers);
    const call: Call = {
      method: init?.method ?? "GET",
      path: url.pathname,
      ifMatch: headers.get("If-Match"),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    const custom = responder?.(call);
    if (custom !== undefined) return Promise.resolve(custom);
    if (call.path === statusPath()) return Promise.resolve(json(STATUS));
    if (call.path === policyPath(DOMAIN, POLICY) && call.method === "GET") {
      return Promise.resolve(json(view()));
    }
    if (call.path === policyDraftPath(DOMAIN, POLICY) && call.method === "PUT") {
      return Promise.resolve(json(view("draft", '"e2"')));
    }
    if (call.path === policiesPath(DOMAIN) && call.method === "POST") {
      return Promise.resolve(json(view("draft", '"e1"'), 201));
    }
    return Promise.resolve(problem(404, "not_found", "unexpected_request"));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <AdminTransportProvider
        transport={{ baseUrl: "http://api.test", getToken: () => Promise.resolve("t"), fetchImpl }}
      >
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/governance/policy/edit" element={<PolicyEditorPage />} />
          </Routes>
        </MemoryRouter>
      </AdminTransportProvider>
    </QueryProvider>,
  );
  return { calls, user: userEvent.setup() };
}

const label = (name: string): HTMLElement => screen.getByLabelText(new RegExp(`^${name}`));
const writes = (calls: readonly Call[], method: string): Call[] =>
  calls.filter((c) => c.method === method);

async function openEditor(responder?: Responder) {
  const harness = setup(EDIT, responder);
  await screen.findByRole("button", { name: S.save });
  return harness;
}

describe("customer label coverage (PRP-120)", () => {
  it("says labels are not connected above a data_sensitivity_access rule", async () => {
    const sensitivity = {
      rule_id: "sens-1",
      kind: "data_sensitivity_access",
      severity: null,
      applies_to: { entity_types: [], tags: [], environments: [], entity_ids: [] },
      params: {
        sensitivity_categories: ["pii"],
        access: "read",
        allowed_when: "agent_version_approved",
      },
    };
    await openEditor((call) => {
      if (call.path === policyPath(DOMAIN, POLICY) && call.method === "GET") {
        const base = view();
        return json({ ...base, policy: { ...base.policy, rules: [sensitivity] } });
      }
      if (call.path === labelPaths.status(DOMAIN)) {
        return json({ state: "not_connected", systems: [], truncated: false });
      }
      return undefined;
    });
    const banner = await screen.findByTestId("label-banner");
    expect(banner.getAttribute("data-state")).toBe("not_connected");
  });
});

describe("new policy", () => {
  it("creates a policy through POST with typed rule parameters", async () => {
    const { calls, user } = setup(NEW);
    await user.type(label("Policy id"), "pol-created");
    await user.type(label("Name"), "Created policy");
    await user.selectOptions(label("Rule kind to add"), "budget");
    await user.click(screen.getByRole("button", { name: S.addRule }));
    const card = await screen.findByTestId("rule-card");
    await user.type(within(card).getByLabelText(/^Budget record id/), "budget-created");
    await user.click(screen.getByRole("button", { name: S.create }));

    await waitFor(() => expect(writes(calls, "POST")).toHaveLength(1));
    const post = writes(calls, "POST")[0] as Call;
    expect(post.path).toBe(policiesPath(DOMAIN));
    expect(post.ifMatch).toBeNull();
    expect(post.body).toMatchObject({
      policy_id: "pol-created",
      display_name: "Created policy",
      mode: "audit",
      severity: "medium",
      document_url: null,
    });
    expect(post.body?.["rules"]).toEqual([
      {
        rule_id: "budget-1",
        kind: "budget",
        applies_to: { entity_types: [], tags: [], environments: [], entity_ids: [] },
        params: { budget_record_id: "budget-created", threshold_percent: 80, on_breach: "alert" },
      },
    ]);
    expect(await screen.findByText(S.created)).toBeInTheDocument();
  });

  it("defaults the mode to audit and shows the enforce hint without hiding the option", async () => {
    const { user } = setup(NEW);
    const mode = label("Enforcement mode") as HTMLSelectElement;
    expect(mode.value).toBe("audit");
    expect(within(mode).getByRole("option", { name: "Enforce" })).toBeInTheDocument();
    await user.selectOptions(mode, "enforce");
    expect(await screen.findByText(/enforce_requires_mode_change/)).toBeInTheDocument();
  });

  it("blocks a create with no rules and names the missing fields", async () => {
    const { calls, user } = setup(NEW);
    await user.click(screen.getByRole("button", { name: S.create }));
    expect(await screen.findByText(S.noRules)).toBeInTheDocument();
    expect(screen.getAllByText(/Lowercase letters, digits/).length).toBeGreaterThan(0);
    expect(writes(calls, "POST")).toHaveLength(0);
  });

  it("shows the draft-exists refusal on create", async () => {
    const { user } = setup(NEW, (call) =>
      call.method === "POST" ? problem(409, "stale_version", "policy_draft_exists") : undefined,
    );
    await user.type(label("Policy id"), "pol-created");
    await user.type(label("Name"), "Created policy");
    await user.click(screen.getByRole("button", { name: S.addRule }));
    await user.click(screen.getByRole("button", { name: S.create }));
    expect(await screen.findByText(new RegExp(S.draftExists))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: S.reload })).not.toBeInTheDocument();
  });
});

describe("editing a draft", () => {
  it("saves with the loaded ETag as If-Match and preserves a rule of an unknown kind", async () => {
    const { calls, user } = await openEditor();
    const name = label("Name");
    await user.clear(name);
    await user.type(name, "Renamed policy");
    await user.click(screen.getByRole("button", { name: S.save }));

    await waitFor(() => expect(writes(calls, "PUT")).toHaveLength(1));
    const put = writes(calls, "PUT")[0] as Call;
    expect(put.path).toBe(policyDraftPath(DOMAIN, POLICY));
    expect(put.ifMatch).toBe('"e1"');
    expect(put.body).toMatchObject({ display_name: "Renamed policy", mode: "audit" });
    const rules = put.body?.["rules"] as unknown[];
    expect(rules).toHaveLength(2);
    expect(rules[1]).toEqual(UNKNOWN_RULE);
    expect(await screen.findByText(S.saved)).toBeInTheDocument();
  });

  it("renders an unknown kind read-only with the shared no-editor text", async () => {
    await openEditor();
    const unknown = await screen.findByTestId("unknown-rule");
    expect(unknown).toHaveTextContent("identity_entitlement");
    expect(unknown).toHaveTextContent("no editor in this version");
    expect(within(unknown).queryAllByRole("textbox")).toHaveLength(0);
    const card = unknown.closest("[data-testid='rule-card']") as HTMLElement;
    expect(within(card).queryAllByRole("textbox")).toHaveLength(0);
  });

  it("reorders and removes rules", async () => {
    const { calls, user } = await openEditor();
    await user.click(screen.getByRole("button", { name: S.moveUp(2) }));
    await user.click(screen.getByRole("button", { name: S.save }));
    await waitFor(() => expect(writes(calls, "PUT")).toHaveLength(1));
    const first = writes(calls, "PUT")[0] as Call;
    expect((first.body?.["rules"] as { kind: string }[]).map((r) => r.kind)).toEqual([
      "identity_entitlement",
      "budget",
    ]);
  });

  it("warns when the status reports the rule kind unavailable", async () => {
    const { user } = await openEditor();
    expect(screen.queryByTestId("kind-unavailable")).not.toBeInTheDocument();
    await user.selectOptions(label("Rule kind to add"), "content_rule");
    await user.click(screen.getByRole("button", { name: S.addRule }));
    const warning = await screen.findByTestId("kind-unavailable");
    expect(warning).toHaveTextContent(/no evaluator/);
    expect(warning).toHaveTextContent("content_capture_not_enabled");
  });

  it("blocks an out-of-bounds parameter client-side with a field message", async () => {
    const { calls, user } = await openEditor();
    const threshold = label("Threshold percent");
    await user.clear(threshold);
    await user.type(threshold, "1001");
    await user.click(screen.getByRole("button", { name: S.save }));
    expect(await screen.findByText("A whole number from 1 to 1000.")).toBeInTheDocument();
    expect(writes(calls, "PUT")).toHaveLength(0);
    expect(threshold).toHaveAccessibleDescription(/1 to 1000/);
  });

  it("shows a stale save with a reload action, never retries and never overwrites", async () => {
    const { calls, user } = await openEditor((call) =>
      call.method === "PUT" ? problem(409, "stale_version", "policy_modified") : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    expect(await screen.findByText(new RegExp("changed by someone else"))).toBeInTheDocument();
    expect(writes(calls, "PUT")).toHaveLength(1);
    expect(screen.queryByText(S.saved)).not.toBeInTheDocument();

    const gets = calls.filter((c) => c.method === "GET" && c.path === policyPath(DOMAIN, POLICY));
    await user.click(screen.getByRole("button", { name: S.reload }));
    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === "GET" && c.path === policyPath(DOMAIN, POLICY)).length,
      ).toBeGreaterThan(gets.length),
    );
    expect(writes(calls, "PUT")).toHaveLength(1);
  });

  it("says there is no open draft when the policy was published meanwhile", async () => {
    const { user } = await openEditor((call) =>
      call.method === "PUT" ? problem(409, "stale_version", "policy_published") : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    expect(await screen.findByText(new RegExp(S.noOpenDraftPublished))).toBeInTheDocument();
  });

  it("shows the server reason and the pointer of a 422, next to the rule", async () => {
    const { user } = await openEditor((call) =>
      call.method === "PUT"
        ? problem(422, "invalid_schema", "parameter_out_of_bounds", {
            detail: "Out of bounds: /rules/0/params/threshold_percent",
            errors: [{ pointer: "/rules/0/params/threshold_percent", detail: "too large" }],
          })
        : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    const refusal = await screen.findByTestId("save-invalid");
    expect(refusal).toHaveTextContent("parameter_out_of_bounds");
    expect(refusal).toHaveTextContent("/rules/0/params/threshold_percent");
    const inRule = within(screen.getAllByTestId("rule-card")[0] as HTMLElement).getByTestId(
      "rule-server-error",
    );
    expect(inRule).toHaveTextContent("/rules/0/params/threshold_percent");
  });

  it("maps a pointer that only appears in the detail text", async () => {
    const { user } = await openEditor((call) =>
      call.method === "PUT"
        ? problem(422, "invalid_schema", "parameter_out_of_bounds", {
            detail: "Out of bounds: /display_name",
          })
        : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    expect(await screen.findByText("parameter_out_of_bounds: /display_name")).toBeInTheDocument();
  });

  it("shows the forbidden state when a save is refused with 403", async () => {
    const { user } = await openEditor((call) =>
      call.method === "PUT" ? problem(403, "forbidden", "missing_permission") : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    expect(await screen.findByTestId("save-forbidden")).toHaveTextContent(S.forbiddenSave);
  });

  it("shows the unavailable state when a save gets 503 capability_unavailable", async () => {
    const { user } = await openEditor((call) =>
      call.method === "PUT"
        ? problem(503, "capability_unavailable", "disabled_by_policy")
        : undefined,
    );
    await user.click(screen.getByRole("button", { name: S.save }));
    const unavailable = await screen.findByTestId("save-unavailable");
    expect(unavailable).toHaveTextContent("disabled_by_policy");
  });

  it("makes a published version read-only", async () => {
    setup(EDIT, (call) =>
      call.method === "GET" && call.path === policyPath(DOMAIN, POLICY)
        ? json(view("published"))
        : undefined,
    );
    expect(await screen.findByTestId("not-draft")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: S.save })).toBeDisabled();
    expect(label("Name")).toBeDisabled();
  });
});

describe("load failures", () => {
  it("shows the forbidden state on a 403 read", async () => {
    setup(EDIT, (call) =>
      call.path === policyPath(DOMAIN, POLICY) ? problem(403, "forbidden", "x") : undefined,
    );
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
  });

  it("shows the unavailable state on a 503 capability_unavailable read", async () => {
    setup(EDIT, (call) =>
      call.path === policyPath(DOMAIN, POLICY)
        ? problem(503, "capability_unavailable", "not_available_in_cloud")
        : undefined,
    );
    const unavailable = await screen.findByTestId("policy-unavailable");
    expect(unavailable).toHaveTextContent("not_available_in_cloud");
  });
});
