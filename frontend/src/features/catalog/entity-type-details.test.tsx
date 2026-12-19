import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { AdminTransportProvider } from "../admin/shared/transport";
import { EntityTypeRows, relationLabel } from "./EntityTypeDetails";
import type { CatalogEntityView } from "./explorerTypes";

afterEach(cleanup);

const base: CatalogEntityView = {
  id: "x",
  entity_type: "grant",
  domain_id: "d",
  version: 1,
  etag: "e",
  lifecycle_status: "active",
  updated_at: "2026-10-20T10:00:00Z",
};

// PRP-118: run-as subjects mount the identity panel, which reads through the API client. These
// tests answer it with "no identity" so they keep checking only their own rows.
const noIdentity: typeof fetch = (input) => {
  // PRP-120: a grounding source also reads the label status of its domain.
  if (String(input).includes("/catalog/labels/")) {
    return Promise.resolve(
      new Response(JSON.stringify({ state: "not_connected", systems: [], truncated: false }), {
        status: 200,
      }),
    );
  }
  return Promise.resolve(
    new Response(
      JSON.stringify({ subject_id: "x", identities: [], truncated: false, domain_ids: [] }),
      {
        status: 200,
      },
    ),
  );
};

function show(entity: CatalogEntityView): void {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl: noIdentity,
    maxRetries: 0,
  });
  render(
    <QueryProvider client={client}>
      <AdminTransportProvider
        transport={{
          baseUrl: "http://api.test",
          getToken: () => Promise.resolve("t"),
          fetchImpl: noIdentity,
        }}
      >
        <MemoryRouter>
          <dl>
            <EntityTypeRows entity={entity} />
          </dl>
        </MemoryRouter>
      </AdminTransportProvider>
    </QueryProvider>,
  );
}

describe("grounding source sensitivity rows (PRP-120)", () => {
  const labelled = {
    ...base,
    entity_type: "grounding_source",
    external_labels: [
      {
        system: "purview",
        label_kind: "sensitivity_label",
        label_id: "synthetic-label-a",
        label_name: "Synthetic confidential",
      },
    ],
  } as unknown as CatalogEntityView;

  it("shows a steward value and says the customer label is overridden", async () => {
    show({ ...labelled, sensitivity_categories: ["financial"] } as CatalogEntityView);
    expect(screen.getByTestId("sensitivity-value").textContent).toContain("financial");
    expect(screen.getByTestId("sensitivity-source").textContent).toContain("steward value");
    expect(screen.getByTestId("customer-label").textContent).toContain("Synthetic confidential");
    expect(screen.getByTestId("label-overridden").textContent).toContain(
      "overridden by steward value",
    );
    expect((await screen.findByTestId("label-banner")).getAttribute("data-state")).toBe(
      "not_connected",
    );
  });

  it("says the value follows the labels when nothing is declared", async () => {
    show(labelled);
    expect(screen.getByTestId("sensitivity-source").textContent).toContain("customer labels");
    expect(screen.queryByTestId("label-overridden")).toBeNull();
    await screen.findByTestId("label-banner");
  });

  it("reads as not assessed with no value and no label, never as none", async () => {
    show({ ...base, entity_type: "grounding_source" });
    expect(screen.getByTestId("sensitivity-source").textContent).toBe("Not assessed");
    expect(screen.getByTestId("customer-labels").textContent).toContain("No customer labels");
    await screen.findByTestId("label-banner");
  });
});

describe("entity type renderers", () => {
  it("labels grants_access_to and keeps other relations raw", () => {
    expect(relationLabel("grants_access_to")).toBe("grants access to");
    expect(relationLabel("uses_model")).toBe("uses_model");
  });

  it("renders a Grant with a linked MCP server target and its limits", () => {
    show({
      ...base,
      enabled: true,
      principal: { kind: "user", object_id: "o", display: "Ana" },
      target: { kind: "mcp_server", ref: "commercial:e2e:catalog:mcp_server:t" },
      limits: { mcp_calls_per_minute: 60 },
    });
    expect(screen.getByTestId("grant-principal")).toHaveTextContent("Ana (user)");
    const target = within(screen.getByTestId("grant-target"));
    expect(target.getByRole("link", { name: "Open T" })).toHaveAttribute(
      "href",
      "/catalog/entity?entity_id=commercial%3Ae2e%3Acatalog%3Amcp_server%3At",
    );
    expect(target.getByText("commercial:e2e:catalog:mcp_server:t")).toHaveAttribute(
      "data-slot",
      "entity-id",
    );
    expect(screen.getByTestId("grant-limits")).toHaveTextContent("60 MCP calls/min");
  });

  it("renders an McpServer with auth kind only and flags destructive tools", () => {
    show({
      ...base,
      entity_type: "mcp_server",
      url: "https://t.example.com/mcp",
      transport: "sse",
      auth: { kind: "managed_identity" },
      tools: [{ name: "drop", annotations: { destructive_hint: true } }],
    });
    expect(screen.getByTestId("mcp-auth")).toHaveTextContent("managed_identity");
    expect(screen.getByTestId("mcp-tool")).toHaveTextContent("drop (destructive)");
  });

  it("renders only the run-as identity rows for an agent", () => {
    show({ ...base, entity_type: "agent" });
    expect(screen.queryByTestId("grant-principal")).toBeNull();
    expect(screen.getByTestId("identity-rows")).toBeInTheDocument();
  });

  it("renders nothing for types that cannot run as an identity", () => {
    show({ ...base, entity_type: "owner" });
    expect(screen.queryByTestId("grant-principal")).toBeNull();
    expect(screen.queryByTestId("identity-rows")).toBeNull();
  });
});
