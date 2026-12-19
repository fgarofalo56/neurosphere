import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { runAsPath, subjectIdentityPath } from "./api";
import { IdentityPanel } from "./IdentityPanel";
import { RunAsField } from "./RunAsField";
import { IDENTITY_STRINGS as S } from "./strings";
import {
  EMPTY_RUN_AS,
  offersRunAsField,
  runAsBody,
  runAsProblems,
  type IdentityView,
  type SubjectIdentityResponse,
} from "./types";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

afterEach(cleanup);

const DOMAIN = "commercial:contoso:catalog:domain:finance";
const SUBJECT = "commercial:contoso:foundry:agent_version:bot/v1";
const CLIENT = "00000000-0000-4000-8000-0000000000a1";
const NOW = "2026-12-18T08:00:00Z";

function identity(over: Partial<IdentityView> = {}): IdentityView {
  return {
    identity_id: "commercial:contoso:entra:workload_identity:c-x",
    display_name: "Bot identity",
    identity_kind: "managed_identity_user",
    client_id: CLIENT,
    resource_id: null,
    discovery: "declared",
    runs_as_edge_id: "commercial:contoso:entra:runs_as:x",
    runs_as_status: "asserted",
    collection: "not_collected",
    collection_reason: null,
    collected_at: null,
    planes: [],
    unmatched_targets: null,
    entitlements: [],
    entitlements_truncated: false,
    ...over,
  };
}

const ENTITLEMENT = {
  edge_id: "commercial:contoso:entra:entitled_to:1",
  target_id: "commercial:contoso:foundry:grounding_source:docs",
  target_type: "grounding_source",
  target_name: "Docs",
  grant_kind: "azure_role_assignment",
  role_or_permission: "Owner-ish",
  scope_ref: "/subscriptions/sub-synthetic-1",
  plane: "control" as const,
  access: "admin" as const,
  access_reason: "unmapped_role",
  source: "arm",
  first_observed: NOW,
  last_observed: NOW,
  valid_to: null,
};

interface Call {
  method: string;
  path: string;
  body: unknown;
}

function mount(view: SubjectIdentityResponse, declare?: { status: number; body: unknown }) {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input));
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    calls.push({ method, path: url.pathname, body });
    if (method === "POST" && url.pathname === runAsPath(DOMAIN)) {
      return Promise.resolve(
        new Response(JSON.stringify(declare?.body ?? {}), { status: declare?.status ?? 201 }),
      );
    }
    if (url.pathname === subjectIdentityPath(DOMAIN, SUBJECT)) {
      return Promise.resolve(new Response(JSON.stringify(view), { status: 200 }));
    }
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <MemoryRouter>
        <IdentityPanel domain={DOMAIN} entityId={SUBJECT} canDeclare />
      </MemoryRouter>
    </QueryProvider>,
  );
  return { calls };
}

function response(identities: IdentityView[]): SubjectIdentityResponse {
  return { subject_id: SUBJECT, identities, truncated: false, domain_ids: [DOMAIN] };
}

describe("run-as model", () => {
  it("offers the field for agent, tool and mcp_server only", () => {
    expect(["agent", "tool", "mcp_server"].every(offersRunAsField)).toBe(true);
    expect(offersRunAsField("model_deployment")).toBe(false);
    expect(offersRunAsField("agent_version")).toBe(false);
  });

  it("validates GUIDs and resource ids and drops empty parts from the body", () => {
    expect(runAsProblems({ ...EMPTY_RUN_AS, clientId: "nope" })).toEqual({ clientId: "client" });
    expect(runAsProblems({ ...EMPTY_RUN_AS, resourceId: "/tenants/x" })).toEqual({
      resourceId: "resource",
    });
    expect(runAsBody(SUBJECT, { ...EMPTY_RUN_AS, clientId: ` ${CLIENT} ` })).toEqual({
      subject_id: SUBJECT,
      identity_kind: "managed_identity_user",
      client_id: CLIENT,
    });
  });
});

describe("identity panel", () => {
  it("says not collected in words, never an empty table", async () => {
    mount(response([identity()]));
    const banner = await screen.findByTestId("identity-collection");
    expect(banner).toHaveTextContent(S.panel.states.not_collected ?? "");
    expect(banner).toHaveTextContent("not the same as no access");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows partial state, reason, unmatched count and entitlement rows", async () => {
    mount(
      response([
        identity({
          collection: "partial",
          collection_reason: "surface_not_enabled",
          collected_at: NOW,
          planes: ["azure_rbac", "directory"],
          unmatched_targets: 2,
          entitlements: [ENTITLEMENT],
        }),
      ]),
    );
    const banner = await screen.findByTestId("identity-collection");
    expect(banner).toHaveTextContent("partial");
    expect(screen.getByTestId("identity-collection-reason")).toHaveTextContent(
      "surface_not_enabled",
    );
    expect(screen.getByTestId("identity-unmatched")).toHaveTextContent("2 grants");
    const row = screen.getByTestId("identity-entitlement");
    expect(within(row).getByText("Owner-ish")).toBeInTheDocument();
    expect(row).toHaveTextContent("admin (unmapped role, shown as admin)");
    expect(row).toHaveTextContent("control");
    expect(row).toHaveTextContent("arm");
  });

  it("says when no identity is declared", async () => {
    mount(response([]));
    expect(await screen.findByTestId("identity-none")).toHaveTextContent(S.panel.none);
  });

  it("declares a run-as identity through the run-as route", async () => {
    const user = userEvent.setup();
    const { calls } = mount(response([]));
    await user.click(await screen.findByTestId("identity-declare"));
    await user.click(screen.getByTestId("run-as-client-id"));
    await user.paste(CLIENT);
    await user.click(screen.getByTestId("identity-declare-submit"));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST")).toBe(true);
    });
    const post = calls.find((c) => c.method === "POST");
    expect(post?.path).toBe(runAsPath(DOMAIN));
    expect(post?.body).toEqual({
      subject_id: SUBJECT,
      identity_kind: "managed_identity_user",
      client_id: CLIENT,
    });
  });

  it(
    "does not send an invalid client id and shows the refusal reason",
    { timeout: 20000 },
    async () => {
      const user = userEvent.setup();
      const { calls } = mount(response([]), {
        status: 403,
        body: {
          type: "about:blank",
          title: "Forbidden",
          status: 403,
          code: "forbidden",
          retryable: false,
          correlation_id: "c",
          reason: "domain_not_curatable",
        },
      });
      await user.click(await screen.findByTestId("identity-declare"));
      await user.type(screen.getByTestId("run-as-client-id"), "not-a-guid");
      await user.click(screen.getByTestId("identity-declare-submit"));
      expect(calls.some((c) => c.method === "POST")).toBe(false);
      expect(screen.getByText(S.field.badClientId)).toBeInTheDocument();
      await user.clear(screen.getByTestId("run-as-client-id"));
      await user.click(screen.getByTestId("run-as-client-id"));
      await user.paste(CLIENT);
      await user.click(screen.getByTestId("identity-declare-submit"));
      expect(await screen.findByText(/domain_not_curatable/)).toBeInTheDocument();
    },
  );
});

describe("run-as field", () => {
  it("renders labelled inputs", () => {
    render(<RunAsField value={EMPTY_RUN_AS} onChange={() => undefined} />);
    expect(screen.getByRole("group", { name: S.field.legend })).toBeInTheDocument();
    expect(screen.getByLabelText(S.field.clientId)).toBeInTheDocument();
    expect(screen.getByLabelText(S.field.resourceId)).toBeInTheDocument();
  });
});
