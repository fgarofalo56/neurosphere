import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryProvider, createApiClient } from "../../../../api/index.js";
import { CATALOG_ACCESS_ROUTE } from "../../paths";
import { catalogExplorerRoutes } from "../../routes";
import { couldPath } from "./hooks";
import { COULD_STRINGS as S } from "./strings";
import type { CouldResponse, CouldRowView } from "./types";

vi.mock("../../../../app/domain", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../../app/domain")>();
  return {
    ...actual,
    useSelectedDomain: () => ({
      domainId: "commercial:contoso:catalog:domain:finance",
      domains: [],
      setDomain: () => undefined,
      status: "ready" as const,
    }),
  };
});

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

afterEach(cleanup);

const NOW = "2026-10-20T10:00:00Z";
const ASSET = "commercial:contoso:catalog:grounding_source:ledger";

function row(over: Partial<CouldRowView> = {}): CouldRowView {
  return {
    asset_id: ASSET,
    asset_name: "Ledger",
    sensitivity_source: "curated",
    subject_id: "commercial:contoso:catalog:agent:budget-bot",
    subject_type: "agent",
    subject_name: "Budget bot",
    subject_domain_id: null,
    identity_id: "commercial:contoso:entra:workload_identity:bot-mi",
    identity_name: "bot-mi",
    identity_kind: "managed_identity",
    identity_collection: "collected",
    runs_as_edge_id: "e:runs",
    entitled_to_edge_id: "e:ent",
    grant_kind: "azure_rbac",
    role_or_permission: "Contributor",
    access: "write",
    plane: "data",
    scope_ref: null,
    source: "azure_rbac",
    first_observed: NOW,
    last_observed: NOW,
    did: false,
    did_modes: [],
    evidence_ids: ["e:ent", "e:runs"],
    ...over,
  };
}

function result(over: Partial<CouldResponse> = {}): CouldResponse {
  return {
    rows: [row()],
    assets: [],
    unassessed_assets: null,
    unassessed_count: null,
    truncated: false,
    truncated_reason: null,
    assets_scanned: 1,
    bound: { max_assets: 500, max_rows: 1000, timeout_ms: 5000 },
    coverage: {
      state: "partial",
      identities_by_state: { collected: 1, not_collected: 2 },
      subjects_without_identity: 1,
      subjects_checked: 4,
      subjects_check_truncated: false,
      planes_collected: ["azure_rbac"],
      oldest_collected_at: NOW,
      newest_collected_at: NOW,
      data_plane_statement: "Data service permissions are mostly not collected.",
    },
    label_coverage: null,
    ...over,
  };
}

interface Call {
  path: string;
  body: unknown;
}

function mount(reply: unknown): { calls: Call[] } {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input));
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    calls.push({ path: url.pathname, body });
    const known = url.pathname === couldPath();
    return Promise.resolve(
      new Response(JSON.stringify(known ? reply : { status: 404 }), { status: known ? 200 : 404 }),
    );
  });
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl,
    maxRetries: 0,
  });
  const router = createMemoryRouter(catalogExplorerRoutes, {
    initialEntries: [`/${CATALOG_ACCESS_ROUTE}`],
  });
  render(
    <QueryProvider client={client}>
      <RouterProvider router={router} />
    </QueryProvider>,
  );
  return { calls };
}

async function run(): Promise<void> {
  const user = userEvent.setup();
  await user.click(await screen.findByTestId("run-could"));
}

describe("who could use this data", () => {
  it("posts the preset and shows rows with the did column and coverage", async () => {
    const { calls } = mount(result());
    await run();
    const table = await screen.findByRole("table", { name: S.table.label });
    const found = calls.find((c) => c.path === couldPath());
    expect(found?.body).toEqual({
      sensitivity_categories: ["pii"],
      min_access: "write",
      plane: "any",
      include_unassessed: false,
    });
    const r = within(table).getByTestId("could-row");
    expect(within(r).getByText(S.table.didNo)).toBeTruthy();
    expect(within(r).getByText("Contributor (azure_rbac)")).toBeTruthy();
    const coverage = screen.getByTestId("could-coverage");
    expect(coverage.textContent).toContain("mostly not collected");
    expect(coverage.textContent).toContain(S.coverage.partial);
  });

  it("shows a partial banner when truncated and never says complete", async () => {
    mount(result({ truncated: true, truncated_reason: "max_rows" }));
    await run();
    const banner = await screen.findByTestId("could-partial");
    expect(banner.textContent).toContain(S.reasons["max_rows"]);
  });

  it("with nothing collected shows coverage and the not-the-same-as-no-one empty state", async () => {
    mount(
      result({
        rows: [],
        coverage: { ...result().coverage, state: "not_collected", planes_collected: [] },
      }),
    );
    await run();
    await waitFor(() => expect(screen.getByTestId("could-coverage")).toBeTruthy());
    expect(screen.getByTestId("could-coverage").textContent).toContain(S.coverage.notCollected);
    expect(screen.getByTestId("could-empty").textContent).toContain("does not mean no one");
  });

  it("uses no claim of safety or compliance", async () => {
    mount(result());
    await run();
    await screen.findByTestId("could-summary");
    const text = (screen.getByTestId("question-could").textContent ?? "").toLowerCase();
    for (const word of ["least privilege", "secure", "compliant"]) {
      expect(text).not.toContain(word);
    }
  });
});
