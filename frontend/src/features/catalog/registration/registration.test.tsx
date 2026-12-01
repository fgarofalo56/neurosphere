import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../api/index.js";
import { DomainProvider } from "../../../app/domain";
import { createStubMsalInstance } from "../../../../tests/e2e-support/stubMsal";
import { EntityFormPanel } from "../EntityForm";
import { buildBody, initialValues, validate } from "../entityFormModel";
import { domainEntitiesPath } from "../paths";
import { RegistrationTransportContext } from "./api";
import { isSemver, listProblem, parseList } from "./fields";

// PRP-76 item 5: registration fields, semver block, edge assertion after save, warning notice.

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

const API = "http://api.test";
const DOMAIN = "commercial:e2e:sandbox:domain:finance";
const OWNER = "commercial:e2e:catalog:owner:finance-team";
const LEDGER = "commercial:e2e:catalog:grounding_source:ledger-store";
const ARCHIVE = "commercial:e2e:catalog:grounding_source:archive-store";
const NEW_ID = "commercial:e2e:catalog:agent:registered-agent";
const LIST_PATH = domainEntitiesPath(DOMAIN);
const EDGE_PATH = "/api/v1/catalog/edge-assertions";

const account: AccountInfo = {
  homeAccountId: "home-registration",
  environment: "login.example.invalid",
  tenantId: "test-tenant",
  username: "someone@example.invalid",
  localAccountId: "local",
  name: "Test User",
  idTokenClaims: { roles: ["Steward"] },
};

function msal(): IPublicClientApplication {
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  return {
    ...base,
    getAllAccounts: () => [account],
    getActiveAccount: () => account,
  } as unknown as IPublicClientApplication;
}

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": status >= 400 ? "application/problem+json" : "application/json",
      ...headers,
    },
  });
}

function problem(status: number, code: string, reason: string): Response {
  return json({ code, reason, title: reason, status, retryable: false }, status);
}

interface Call {
  readonly method: string;
  readonly url: URL;
  readonly body: unknown;
}
type Handler = (call: Call) => Response;

function useApi(routes: Record<string, Handler | Response>) {
  const calls: Call[] = [];
  const fetchImpl: typeof fetch = (input, init) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw);
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    if (url.pathname === "/api/v1/me/domains") {
      return Promise.resolve(
        json({
          items: [
            {
              domain_id: DOMAIN,
              display_name: "Finance",
              display_name_source: "catalog",
              cloud: "commercial",
              permissions: ["data.read", "catalog.curate"],
            },
          ],
        }),
      );
    }
    const call: Call = { method, url, body };
    calls.push(call);
    const route = routes[`${method} ${url.pathname}`];
    if (route === undefined)
      return Promise.reject(new Error(`unhandled: ${method} ${url.pathname}`));
    return Promise.resolve(typeof route === "function" ? route(call) : route.clone());
  };
  return { calls, fetchImpl };
}

function mount(fetchImpl: typeof fetch, onSaved: (id: string) => void, withTransport = false) {
  const client = createApiClient({
    baseUrl: API,
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl,
    maxRetries: 0,
  });
  const form = (
    <EntityFormPanel
      domain={DOMAIN}
      onCancel={() => undefined}
      onSaved={(saved) => onSaved(saved.id)}
    />
  );
  const ui: ReactElement = withTransport ? (
    <RegistrationTransportContext.Provider
      value={{ baseUrl: API, getToken: () => Promise.resolve("test-credential"), fetchImpl }}
    >
      {form}
    </RegistrationTransportContext.Provider>
  ) : (
    form
  );
  return render(
    <MsalProvider instance={msal()}>
      <QueryProvider client={client}>
        <DomainProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </DomainProvider>
      </QueryProvider>
    </MsalProvider>,
  );
}

const savedAgent = {
  id: NEW_ID,
  entity_type: "agent",
  domain_id: DOMAIN,
  version: 1,
  etag: "etag-new",
  lifecycle_status: "draft",
  updated_at: "2026-11-30T12:00:00Z",
  display_name: "Registered agent",
};

const owner = {
  id: OWNER,
  entity_type: "owner",
  domain_id: DOMAIN,
  version: 1,
  etag: "e1",
  lifecycle_status: "active",
  updated_at: "2026-11-30T12:00:00Z",
  display_name: "Finance team",
};
const source = (id: string, name: string) => ({
  ...owner,
  id,
  entity_type: "grounding_source",
  display_name: name,
});

function listHandler(call: Call): Response {
  const type = call.url.searchParams.get("entity_type");
  const items =
    type === "owner"
      ? [owner]
      : type === "grounding_source"
        ? [source(LEDGER, "Ledger store"), source(ARCHIVE, "Archive store")]
        : [];
  return json({ items, next_cursor: null });
}

function edgeBody(call: Call) {
  const body = call.body as { relation_type: string; source_id: string; target_id: string };
  return {
    edge: { id: `${body.source_id}:${body.relation_type}:${body.target_id}` },
    created: true,
    ...body,
  };
}

async function fillAgent(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByRole("textbox", { name: /Display name/ }), "Registered agent");
  await user.type(screen.getByRole("textbox", { name: /Platform/ }), "foundry");
  await user.type(screen.getByRole("textbox", { name: /Source id/ }), "foundry-main");
}

async function review(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByTestId("entity-form-review"));
  await user.type(
    await screen.findByRole("textbox", { name: /Reason/, hidden: true }),
    "registering a new agent",
  );
  await user.click(screen.getByRole("button", { name: "Confirm change", hidden: true }));
}

describe("registration field rules", () => {
  it("accepts and refuses semantic versions like the contract pattern", () => {
    for (const ok of ["0.0.1", "1.4.0", "2.0.0-rc.1", "1.0.0+build.5", "10.20.30"]) {
      expect(isSemver(ok)).toBe(true);
    }
    for (const bad of ["1.0", "v1.0.0", "01.0.0", "1.0.0-", "latest", "", "1.0.0 "]) {
      expect(isSemver(bad)).toBe(false);
    }
    expect(isSemver(`1.0.0-${"a".repeat(130)}`)).toBe(false);
  });

  it("parses tags and capabilities and checks their patterns and bounds", () => {
    expect(parseList("a, b  b,c")).toEqual(["a", "b", "c"]);
    expect(listProblem("tags", "finance, beta")).toBeUndefined();
    expect(listProblem("tags", "Finance")).toBe("tag");
    expect(
      listProblem("tags", Array.from({ length: 33 }, (_, i) => `t${String(i)}`).join(",")),
    ).toBe("too_many_tags");
    expect(listProblem("capabilities", "document.summarize, ledger_query")).toBeUndefined();
    expect(listProblem("capabilities", "Document.Summarize")).toBe("capability");
    expect(listProblem("capabilities", "a.b.c.d.e")).toBe("capability");
  });

  it("blocks a bad semver on the AgentVersion form only and builds the PRP-70 fields", () => {
    const values = {
      ...initialValues("agent_version"),
      agent_id: NEW_ID,
      version_label: "spring release",
      semver: "1.0",
      tags: "finance",
      capabilities: "document.summarize",
    };
    expect(validate("agent_version", values)["semver"]).toBe("semver");
    expect(validate("agent_version", { ...values, semver: "1.0.0" })).toEqual({});
    // Free-text version_label is not semver-checked.
    expect(validate("agent_version", { ...values, semver: "" })).toEqual({});
    const body = buildBody("agent_version", { ...values, semver: "1.0.0" }, { now: "t" });
    expect(body).toMatchObject({
      entity_type: "agent_version",
      version_label: "spring release",
      semver: "1.0.0",
      tags: ["finance"],
      capabilities: ["document.summarize"],
    });
    expect(Object.keys(initialValues("agent"))).not.toContain("semver");
    const agent = buildBody(
      "agent",
      {
        ...initialValues("agent"),
        display_name: "A",
        platform: "p",
        source_id: "s",
        environment: "production",
      },
      { now: "t" },
    );
    expect(agent).toMatchObject({ environment: "production" });
    expect(agent).not.toHaveProperty("tags");
  });
});

describe("registration form", () => {
  it("blocks a bad semantic version client-side with a clear message", async () => {
    const user = userEvent.setup();
    const api = useApi({ [`GET ${LIST_PATH}`]: listHandler });
    mount(api.fetchImpl, () => undefined);
    await user.click(await screen.findByRole("combobox", { name: /Entity type/ }));
    await user.click(await screen.findByRole("option", { name: "agent_version" }));
    await user.type(await screen.findByRole("textbox", { name: /Agent id/ }), NEW_ID);
    await user.type(screen.getByRole("textbox", { name: /Version label/ }), "spring release");
    await user.type(screen.getByRole("textbox", { name: /Semantic version/ }), "1.0");
    await user.click(screen.getByTestId("entity-form-review"));
    expect(await screen.findByText(/Not a valid semantic version/)).toBeInTheDocument();
    expect(screen.queryByTestId("change-confirm-dialog")).toBeNull();
    expect(api.calls.some((c) => c.method === "POST")).toBe(false);
  });

  it(
    "asserts the owner and each scope after the save and reports every edge",
    { timeout: 30000 },
    async () => {
      const user = userEvent.setup();
      const onSaved = vi.fn();
      const api = useApi({
        [`GET ${LIST_PATH}`]: listHandler,
        [`POST ${LIST_PATH}`]: json(savedAgent, 201),
        [`POST ${EDGE_PATH}`]: (call) => {
          const relation = (call.body as { relation_type: string }).relation_type;
          if (relation === "owned_by") return json(edgeBody(call), 201);
          if (relation === "reads") return json({ ...edgeBody(call), created: false }, 200);
          return problem(403, "forbidden", "domain_not_curatable");
        },
      });
      mount(api.fetchImpl, onSaved);
      await fillAgent(user);
      await user.type(screen.getByRole("textbox", { name: /Tags/ }), "finance, beta");
      await user.type(screen.getByRole("textbox", { name: /Capabilities/ }), "document.summarize");

      await user.click(screen.getByRole("combobox", { name: /Owner/ }));
      await user.click(await screen.findByRole("option", { name: "Finance team" }));

      const scope = within(screen.getByTestId("scope-picker"));
      await user.click(scope.getByRole("combobox", { name: /Grounding source/ }));
      await user.click(await screen.findByRole("option", { name: "Ledger store" }));
      await user.click(scope.getByTestId("scope-add"));
      await user.click(scope.getByRole("combobox", { name: /Grounding source/ }));
      await user.click(await screen.findByRole("option", { name: "Archive store" }));
      await user.click(scope.getByRole("combobox", { name: /Access/ }));
      await user.click(await screen.findByRole("option", { name: "Writes" }));
      await user.click(scope.getByTestId("scope-add"));

      await user.click(screen.getByTestId("entity-form-review"));
      const rows = (await screen.findAllByTestId("change-diff-row", {}, { timeout: 5000 })).map(
        (r) => r.textContent ?? "",
      );
      expect(rows.some((r) => r.includes("tags") && r.includes("finance"))).toBe(true);
      expect(rows.some((r) => r.includes("capabilities") && r.includes("document.summarize"))).toBe(
        true,
      );
      expect(rows.some((r) => r.includes("owner (owned_by)") && r.includes(OWNER))).toBe(true);
      expect(rows.some((r) => r.includes("data scope (writes)") && r.includes(ARCHIVE))).toBe(true);
      await user.type(
        await screen.findByRole("textbox", { name: /Reason/, hidden: true }),
        "register",
      );
      await user.click(screen.getByRole("button", { name: "Confirm change", hidden: true }));

      const panel = await screen.findByTestId("registration-result");
      await waitFor(() => expect(screen.getAllByTestId("edge-result")).toHaveLength(3));
      expect(within(panel).getByTestId("registration-entity-saved")).toHaveTextContent(NEW_ID);
      const outcomes = screen
        .getAllByTestId("edge-result")
        .map(
          (el) =>
            `${el.getAttribute("data-relation") ?? ""}:${el.getAttribute("data-outcome") ?? ""}`,
        );
      expect(outcomes).toEqual(["owned_by:created", "reads:existed", "writes:failed"]);
      expect(screen.getByTestId("edge-reason")).toHaveTextContent("domain_not_curatable");
      expect(screen.getByTestId("registration-edge-summary")).toHaveTextContent(
        "1 created, 1 already existed, 1 failed.",
      );
      // A failed edge does not hide the saved entity and nothing claims full success.
      expect(panel).not.toHaveTextContent(/complete|compliant/i);
      expect(onSaved).not.toHaveBeenCalled();

      const post = api.calls.find((c) => c.method === "POST" && c.url.pathname === LIST_PATH);
      expect(post?.body).toMatchObject({
        entity_type: "agent",
        tags: ["finance", "beta"],
        capabilities: ["document.summarize"],
      });
      const edges = api.calls.filter((c) => c.url.pathname === EDGE_PATH).map((c) => c.body);
      expect(edges).toEqual([
        { relation_type: "owned_by", source_id: NEW_ID, target_id: OWNER },
        { relation_type: "reads", source_id: NEW_ID, target_id: LEDGER },
        { relation_type: "writes", source_id: NEW_ID, target_id: ARCHIVE },
      ]);

      await user.click(screen.getByTestId("registration-done"));
      expect(onSaved).toHaveBeenCalledWith(NEW_ID);
    },
  );

  it("shows a non-blocking warning notice when the revision write failed", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    const api = useApi({
      [`GET ${LIST_PATH}`]: listHandler,
      [`POST ${LIST_PATH}`]: () =>
        json(savedAgent, 201, { "X-NeuroSphere-Warning": "revision_write_failed" }),
    });
    mount(api.fetchImpl, onSaved, true);
    await fillAgent(user);
    await review(user);
    const warning = await screen.findByTestId("registration-warning");
    expect(warning).toHaveTextContent("its revision could not be written");
    expect(screen.getByTestId("registration-warning-item")).toHaveAttribute(
      "data-code",
      "revision_write_failed",
    );
    expect(screen.getByTestId("registration-entity-saved")).toHaveTextContent(NEW_ID);
    expect(onSaved).not.toHaveBeenCalled();
    await user.click(screen.getByTestId("registration-done"));
    expect(onSaved).toHaveBeenCalledWith(NEW_ID);
  });

  it("goes straight to onSaved when there are no edges and no warning", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    const api = useApi({
      [`GET ${LIST_PATH}`]: listHandler,
      [`POST ${LIST_PATH}`]: json(savedAgent, 201),
    });
    mount(api.fetchImpl, onSaved, true);
    await fillAgent(user);
    await review(user);
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(NEW_ID));
    expect(screen.queryByTestId("registration-result")).toBeNull();
    expect(api.calls.some((c) => c.url.pathname === EDGE_PATH)).toBe(false);
  });

  it("explains an enforced registration policy and a bad version label by reason", async () => {
    const user = userEvent.setup();
    const api = useApi({
      [`GET ${LIST_PATH}`]: listHandler,
      [`POST ${LIST_PATH}`]: problem(422, "invalid_schema", "registration_blocked"),
    });
    mount(api.fetchImpl, () => undefined);
    await fillAgent(user);
    await review(user);
    expect(
      await screen.findByText(/registration policy in enforce mode/, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });
});
