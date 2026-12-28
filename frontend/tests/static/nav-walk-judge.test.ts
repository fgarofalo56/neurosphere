// @vitest-environment node
// The hosted navigation walk is operator-attended, so its pure rule set is checked here (#459).
import { describe, expect, it } from "vitest";
import { judge, type PageProbe } from "../hosted/nav-walk-support";

const settledPage: PageProbe = {
  rows: 0,
  emptyMarkers: 0,
  sourceAware: false,
  notConfigured: false,
  errorBoundary: false,
  hasHeading: true,
  settled: true,
  hasContent: true,
};

const allowed = { reason: "why", owner: "PRP-1" };

describe("hosted nav walk rules", () => {
  it("fails a page that never settled", () => {
    const result = judge("/x", { allowed }, { ...settledPage, settled: false }, [], {});
    expect(result.status).toBe("fail");
    expect(result.failures).toEqual([
      "page never settled (network not idle), so it was not judged",
    ]);
  });

  it("fails a page whose content never rendered", () => {
    const expectation = { content: "step-title", allowed };
    const result = judge("/x", expectation, { ...settledPage, hasContent: false }, [], {});
    expect(result.failures).toEqual(["no step-title content rendered"]);
  });

  it("records a connected source without data as OPEN", () => {
    const probe = { ...settledPage, emptyMarkers: 1, sourceAware: true };
    const expectation = { rows: "r", sources: ["billing" as const], allowed };
    const result = judge("/x", expectation, probe, [], { billing: "connected_no_data" });
    expect(result.status).toBe("pass");
    expect(result.allowed_reason).toContain("OPEN: connected_no_data for billing");
  });
});
