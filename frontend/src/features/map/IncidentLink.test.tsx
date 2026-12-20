import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { QueryProvider, createApiClient } from "../../api/index.js";
import { INCIDENT_LINK_TEXT, IncidentLink } from "./IncidentLink";

afterEach(() => {
  cleanup();
});

const DOMAIN = "commercial:test:catalog:domain:finance";
const NODE = "commercial:test:foundry:agent:claims-bot";
const ID = "inc-0123456789abcdef01234567-1";

function renderWith(items: readonly unknown[], seen: string[], status = 200) {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("test-credential"),
    fetchImpl: (input) => {
      const url = new URL(typeof input === "string" ? input : (input as Request).url);
      seen.push(url.pathname + url.search);
      return Promise.resolve(
        new Response(
          JSON.stringify(
            status === 200 ? { available: true, items, truncated: false } : { title: "no" },
          ),
          {
            status,
            headers: {
              "content-type": status === 200 ? "application/json" : "application/problem+json",
            },
          },
        ),
      );
    },
    maxRetries: 0,
  });
  return render(
    <QueryProvider client={client}>
      <MemoryRouter>
        <IncidentLink domainId={DOMAIN} entityId={NODE} />
      </MemoryRouter>
    </QueryProvider>,
  );
}

describe("map incident link", () => {
  it("links to the open incident of the node", async () => {
    const seen: string[] = [];
    renderWith([{ incident_id: ID, domain_id: DOMAIN }], seen);
    const link = await screen.findByText(INCIDENT_LINK_TEXT);
    expect(link.closest("a")?.getAttribute("href")).toContain(`incident_id=${ID}`);
    expect(seen[0]).toContain("/api/v1/incidents?");
    expect(seen[0]).toContain(`entity_id=${encodeURIComponent(NODE)}`);
    expect(seen[0]).toContain("status=open");
  });

  it("shows nothing for a node with no open incident", async () => {
    const seen: string[] = [];
    renderWith([], seen);
    await waitFor(() => expect(seen).toHaveLength(1));
    expect(screen.queryByTestId("map-incident-link")).toBeNull();
  });

  it("shows nothing when the caller cannot read incidents", async () => {
    const seen: string[] = [];
    renderWith([], seen, 403);
    await waitFor(() => expect(seen).toHaveLength(1));
    expect(screen.queryByTestId("map-incident-link")).toBeNull();
  });
});
