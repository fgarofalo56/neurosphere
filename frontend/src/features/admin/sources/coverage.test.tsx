import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { fakeFetch, problem, renderAdmin, stubResizeObserver } from "../shared/test-support";
import { ADMIN_AREAS } from "../shared/areas";
import { ADMIN_COVERAGE_ROUTE, COVERAGE_PATH } from "./apiPaths";
import { CoveragePage } from "./CoveragePage";
import { adminSourcesRoutes } from "./routes";
import { COVERAGE_STRINGS as S, verificationUrl } from "./strings";
import { COVERAGE_STATES, type CoverageEntry, type CoveragePage as Page } from "./types";

beforeAll(stubResizeObserver);
afterEach(cleanup);

function entry(over: Partial<CoverageEntry> = {}): CoverageEntry {
  return {
    connector_kind: "entra-identity",
    display_name: "Entra identity",
    config_id: "cfg-1",
    state: "healthy",
    reason: null,
    not_built_reason: null,
    coverage_expected: 10,
    coverage_answered: 8,
    freshness_lag_ms: 120000,
    last_run_at: "2026-12-14T09:00:00Z",
    last_success_at: "2026-12-14T08:00:00Z",
    verification_file: null,
    ...over,
  };
}

function serve(page: Page) {
  return fakeFetch((req) =>
    req.url.pathname === COVERAGE_PATH ? { status: 200, body: page } : undefined,
  );
}

async function renderRows(items: CoverageEntry[], truncated = false) {
  const f = serve({ items, truncated });
  renderAdmin(<CoveragePage />, f.impl);
  await screen.findAllByTestId("coverage-row");
}

describe("CoveragePage", () => {
  it("labels and explains every state", async () => {
    await renderRows(
      COVERAGE_STATES.map((state) =>
        entry({ state, config_id: state, connector_kind: `k-${state}`, display_name: state }),
      ),
    );
    const rows = screen.getAllByTestId("coverage-row");
    expect(rows).toHaveLength(COVERAGE_STATES.length);
    for (const state of COVERAGE_STATES) {
      const row = rows.find((r) => r.textContent?.includes(`k-${state}`));
      expect(row, state).toBeDefined();
      const text = S.states[state];
      expect(within(row as HTMLElement).getByText(text.label)).toBeTruthy();
      expect(within(row as HTMLElement).getByTestId("coverage-state-explain").textContent).toBe(
        text.explain,
      );
    }
    expect(S.states.stale.explain).toBe(
      "Not reporting: the worker has not run this connector recently",
    );
    expect(S.states.awaiting_first_run.explain).toBe("Configured; waiting for the first run");
  });

  it("shows Unknown for null coverage and null lag, never 0", async () => {
    await renderRows([
      entry({ coverage_answered: null, coverage_expected: null, freshness_lag_ms: null }),
    ]);
    expect(screen.getByTestId("coverage-answered").textContent).toBe("Unknown");
    expect(screen.getByTestId("coverage-lag").textContent).toBe("Unknown");
  });

  it("shows a real zero as a number and answered of expected", async () => {
    await renderRows([entry({ coverage_answered: 0, coverage_expected: 0, freshness_lag_ms: 0 })]);
    expect(screen.getByTestId("coverage-answered").textContent).toBe("0 of 0");
    expect(screen.getByTestId("coverage-lag").textContent).not.toBe("Unknown");
  });

  it("shows the not-built reason and no configuration", async () => {
    await renderRows([
      entry({
        state: "not_built",
        config_id: null,
        not_built_reason: "Waiting for the vendor export API.",
      }),
    ]);
    expect(screen.getByTestId("coverage-state-explain").textContent).toBe(
      "Waiting for the vendor export API.",
    );
    expect(screen.getAllByText("none").length).toBeGreaterThan(0);
  });

  it("shows a reason as text with the code kept", async () => {
    await renderRows([
      entry({ state: "stale", reason: "connector_runner_not_reporting" }),
      entry({ config_id: "cfg-2", state: "failing", reason: "brand_new_code" }),
    ]);
    expect(screen.getByText("connector_runner_not_reporting")).toBeTruthy();
    expect(
      screen.getByText("The connector runner has not reported for this connector recently."),
    ).toBeTruthy();
    expect(screen.getByText("brand_new_code")).toBeTruthy();
    expect(screen.getByText(S.unknownReason)).toBeTruthy();
  });

  it("shows the truncated banner only when truncated", async () => {
    await renderRows([entry()], true);
    expect(screen.getByTestId("coverage-truncated")).toBeTruthy();
    cleanup();
    await renderRows([entry()], false);
    expect(screen.queryByTestId("coverage-truncated")).toBeNull();
  });

  it("links the published verification page, never a repository path", async () => {
    await renderRows([
      entry({ verification_file: "docs/connectors/verification/otel-genai-tool-service.md" }),
      entry({ config_id: "cfg-2", verification_file: null }),
      entry({ config_id: "cfg-3", verification_file: "docs/connectors/verification/_TEMPLATE.md" }),
    ]);
    const link = screen.getByRole("link", { name: /Verification: Entra identity/ });
    expect(link.getAttribute("href")).toBe(
      "https://fgarofalo56.github.io/neurosphere/connectors/verification/otel-genai-tool-service/",
    );
    expect(screen.getAllByTestId("coverage-no-verification")).toHaveLength(2);
    expect(document.body.innerHTML).not.toContain('href="docs/');
    expect(verificationUrl("../../etc/passwd")).toBeNull();
  });

  it("is reachable by keyboard: the table and its link take focus", async () => {
    await renderRows([
      entry({ verification_file: "docs/connectors/verification/notifications-teams.md" }),
    ]);
    const link = screen.getByRole("link", { name: /Verification/ });
    expect(screen.getByRole("table", { name: S.tableLabel })).toBeTruthy();
    // The page top now carries a help button (PRP-142). In jsdom Tab from that Fluent popover
    // trigger lands on the Tabster root dummy and never reaches the table, so the link is checked
    // for being a real tab stop and then focused; the browser Tab walk is in the a11y specs.
    expect(link.tabIndex).toBeGreaterThanOrEqual(0);
    link.focus();
    expect(document.activeElement).toBe(link);
  });

  it("shows the empty state for no items", async () => {
    const f = serve({ items: [], truncated: false });
    renderAdmin(<CoveragePage />, f.impl);
    const empty = await screen.findByTestId("empty-state");
    expect(within(empty).getByRole("link", { name: "Connect a source" }).getAttribute("href")).toBe(
      "/admin/sources/connectors",
    );
  });

  it("shows the forbidden state for 403", async () => {
    const f = fakeFetch(() => problem(403, "forbidden", "customer_scope_required"));
    renderAdmin(<CoveragePage />, f.impl);
    expect(await screen.findByTestId("forbidden-state")).toBeTruthy();
    expect(screen.queryByTestId("coverage-row")).toBeNull();
  });

  it("says the coverage store is not configured for a 503 admin_coverage_unconfigured", async () => {
    const f = fakeFetch(() => problem(503, "service_unavailable", "admin_coverage_unconfigured"));
    renderAdmin(<CoveragePage />, f.impl);
    expect(await screen.findByTestId("coverage-not-configured")).toBeTruthy();
    expect(screen.getByText(S.notConfigured)).toBeTruthy();
  });

  it("shows a retryable outage for any other 503", async () => {
    const f = fakeFetch(() => problem(503, "service_unavailable", "something_else"));
    renderAdmin(<CoveragePage />, f.impl);
    await waitFor(() => expect(screen.getByTestId("unavailable-state")).toBeTruthy());
  });

  it("is registered as an admin area and a route", () => {
    expect(ADMIN_AREAS.some((a) => a.to === `/${ADMIN_COVERAGE_ROUTE}`)).toBe(true);
    expect(adminSourcesRoutes.some((r) => r.path === ADMIN_COVERAGE_ROUTE)).toBe(true);
  });
});
