import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { axe } from "vitest-axe";
import { principalHref } from "../shared/adminPaths";
import { fakeFetch, problem, renderAdmin, stubResizeObserver } from "../shared/test-support";
import { ClaimPrincipalsPanel } from "./ClaimPrincipalsPanel";
import { CLAIM_PRINCIPALS_PATH } from "./hooks";
import type { ClaimPrincipalsView } from "./types";

beforeAll(stubResizeObserver);
afterEach(cleanup);

const PID = `commercial:t:entra:person:p-${"ab".repeat(32)}`;
const VIEW: ClaimPrincipalsView = {
  window_days: 30,
  truncated: true,
  items: [
    {
      principal_id: PID,
      last_seen_at: "2026-11-18T14:00:00Z",
      roles: ["admin", "viewer"],
      claims: ["owner", "groups"],
      domain_count: 4,
    },
  ],
};

describe("ClaimPrincipalsPanel (issue 333)", () => {
  it("lists each person with roles, source and last use, and links to the principal", async () => {
    const { impl, calls } = fakeFetch((req) =>
      req.url.pathname === CLAIM_PRINCIPALS_PATH ? { body: VIEW } : undefined,
    );
    const { container } = renderAdmin(<ClaimPrincipalsPanel />, impl);
    const row = await screen.findByTestId("claim-principal-row");
    expect(within(row).getByRole("link", { name: PID }).getAttribute("href")).toBe(
      principalHref(PID),
    );
    expect(row.textContent).toContain("admin, viewer");
    expect(row.textContent).toContain("Deployment owner, Group");
    expect(row.querySelector("time")?.getAttribute("datetime")).toContain("2026-11-18");
    expect(screen.getByTestId("claim-principals-truncated")).toBeInTheDocument();
    expect(calls.map((c) => c.method)).toEqual(["GET"]);
    expect((await axe(container)).violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it("shows empty, forbidden and unavailable states apart", async () => {
    const empty = fakeFetch(() => ({ body: { ...VIEW, truncated: false, items: [] } }));
    renderAdmin(<ClaimPrincipalsPanel />, empty.impl);
    expect((await screen.findByTestId("claim-principals-empty")).textContent).toContain(
      "in the last 30 days",
    );
    cleanup();
    const denied = fakeFetch(() => problem(403, "forbidden", "customer_scope_required"));
    renderAdmin(<ClaimPrincipalsPanel />, denied.impl);
    await screen.findByTestId("claim-principals-forbidden-state");
    cleanup();
    const down = fakeFetch(() => problem(503, "dependency_transient", "down"));
    renderAdmin(<ClaimPrincipalsPanel />, down.impl);
    await screen.findByTestId("claim-principals-unavailable-state");
    expect(screen.queryByTestId("claim-principals-empty")).toBeNull();
  });
});
