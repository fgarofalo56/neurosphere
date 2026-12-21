import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ADMIN_AREAS } from "../features/admin/shared/areas";
import { useSandboxStore } from "../features/sandbox/store";
import { NAV_GROUP_STORAGE_KEY, useNavGroupStore } from "./navGroupStore";
import {
  DEFAULT_CLOSED_GROUPS,
  NAV_GROUPS,
  groupNavItems,
  groupOfPath,
  isGroupOpen,
  selectedNavTo,
  type NavGroup,
  type NavItem,
} from "./navigation";
import { buildAppNavItems, useAppNavItems } from "./workspaceNav";

/** The flat entry list before PRP-140 (non-admin entries), as (to, label). */
const PREVIOUS_ENTRIES: readonly (readonly [string, string])[] = [
  ["/", "Home"],
  ["/workspaces/viewer", "Viewer"],
  ["/workspaces/analyst", "Analyst"],
  ["/workspaces/steward", "Steward"],
  ["/workspaces/admin", "Admin"],
  ["/workspaces/auditor", "Auditor"],
  ["/dashboards/cost", "Cost dashboard"],
  ["/dashboards/latency", "Latency dashboard"],
  ["/dashboards/coverage", "Coverage dashboard"],
  ["/reconciliation", "Reconciliation"],
  ["/finops/forecast", "Forecast"],
  ["/finops/chargeback", "Chargeback"],
  ["/federation", "Federation"],
  ["/map", "Map"],
  ["/map/table", "Map table"],
  ["/replay/traces", "Trace replay"],
  ["/catalog", "Catalog"],
  ["/catalog/access", "Data access"],
  ["/quality", "Quality"],
  ["/recommendations", "Recommendations"],
  ["/recommendations/find", "Find an agent"],
  ["/evaluations", "Evaluation results"],
  ["/metrics/product", "Product metrics"],
  ["/review", "Review"],
  ["/actions", "Actions"],
  ["/gateways", "Gateways"],
  ["/catalog/publication", "Publication"],
  ["/catalog/recertifications", "Recertifications"],
  ["/catalog/stale-agents", "Stale agents"],
  ["/catalog/undeclared", "Undeclared agents"],
  ["/catalog/review-queue", "Relationship review"],
  ["/audit", "Audit log"],
  ["/interactions", "Interactions"],
  ["/governance/policies", "Policies"],
  ["/governance/violations", "Violations"],
  ["/governance/exceptions", "Policy exceptions"],
  ["/governance/trail", "Governance trail"],
  ["/governance/enforcement", "Enforcement"],
  ["/compliance", "Compliance evidence"],
  ["/risk", "AI system register"],
  ["/incidents", "Incidents"],
  ["/attestations", "Attestations"],
  ["/attestations/campaigns", "Attestation campaigns"],
  ["/cards", "Agent and model cards"],
  ["/deploy", "Deployment"],
  ["/deploy/capabilities", "Capabilities"],
  ["/admin/execution-control", "Execution control"],
  ["/mcp-admin", "MCP servers"],
  ["/reports", "Reports"],
];

const pair = (i: NavItem): string => `${i.to}\u0000${i.label}`;

function labelsIn(items: readonly NavItem[], group: NavGroup): string[] {
  return items.filter((i) => i.group === group).map((i) => i.label);
}

describe("nav groups", () => {
  it("lists the nine groups in display order", () => {
    expect([...NAV_GROUPS]).toEqual([
      "Overview",
      "Cost & usage",
      "Agents",
      "Quality",
      "Review & curation",
      "Governance",
      "Reports",
      "Platform",
      "Admin",
    ]);
    expect([...DEFAULT_CLOSED_GROUPS]).toEqual(["Platform", "Admin"]);
  });

  it("groups the entries per the mapping, in order, with the admin count derived", () => {
    const items = buildAppNavItems();
    const counts = groupNavItems(items).map((s) => [s.group, s.items.length]);
    expect(counts).toEqual([
      ["Overview", 6],
      ["Cost & usage", 7],
      ["Agents", 6],
      ["Quality", 4],
      ["Review & curation", 6],
      ["Governance", 15],
      ["Reports", 1],
      ["Platform", 4],
      ["Admin", ADMIN_AREAS.length],
    ]);
    expect(labelsIn(items, "Agents")).toEqual([
      "Map",
      "Map table",
      "Trace replay",
      "Catalog",
      "Data access",
      "Find an agent",
    ]);
    expect(labelsIn(items, "Quality")).toEqual([
      "Quality",
      "Recommendations",
      "Evaluation results",
      "Product metrics",
    ]);
    expect(labelsIn(items, "Review & curation")).toEqual([
      "Review",
      "Actions",
      "Recertifications",
      "Stale agents",
      "Undeclared agents",
      "Relationship review",
    ]);
    expect(labelsIn(items, "Governance")).toEqual([
      "Gateways",
      "Publication",
      "Audit log",
      "Interactions",
      "Policies",
      "Violations",
      "Policy exceptions",
      "Governance trail",
      "Enforcement",
      "Compliance evidence",
      "AI system register",
      "Incidents",
      "Attestations",
      "Attestation campaigns",
      "Agent and model cards",
    ]);
    expect(labelsIn(items, "Platform")).toEqual([
      "Deployment",
      "Capabilities",
      "Execution control",
      "MCP servers",
    ]);
  });

  it("keeps every previous entry exactly once with an unchanged (to, label)", () => {
    const expected = [
      ...PREVIOUS_ENTRIES.map(([to, label]) => `${to}\u0000${label}`),
      ...ADMIN_AREAS.map((a) => `${a.to}\u0000Admin: ${a.label}`),
    ].sort();
    const actual = buildAppNavItems().map(pair).sort();
    expect(actual).toEqual(expected);
    expect(new Set(actual).size).toBe(actual.length);
  });

  it("puts every admin area under Admin with the prefix kept", () => {
    const admin = buildAppNavItems().filter((i) => i.group === "Admin");
    expect(admin.map((i) => i.label)).toEqual(ADMIN_AREAS.map((a) => `Admin: ${a.label}`));
  });

  it("assigns every entry a group from NAV_GROUPS and loses none when grouping", () => {
    const items = buildAppNavItems();
    for (const item of items) {
      expect(NAV_GROUPS, item.label).toContain(item.group);
    }
    const grouped = groupNavItems(items).flatMap((s) => s.items);
    expect(grouped).toHaveLength(items.length);
    expect(groupNavItems(items).some((s) => s.group === undefined)).toBe(false);
  });

  it("lists Sandbox under Overview while sandbox mode is on", () => {
    useSandboxStore.setState({ enabled: true });
    try {
      const { result } = renderHook(() => useAppNavItems());
      const sandbox = result.current.find((i) => i.label === "Sandbox");
      expect(sandbox?.group).toBe("Overview");
      expect(labelsIn(result.current, "Overview")).toHaveLength(7);
    } finally {
      useSandboxStore.setState({ enabled: false });
    }
  });

  it("drops empty groups", () => {
    const sections = groupNavItems([
      { to: "/a", label: "A", group: "Admin" },
      { to: "/b", label: "B", group: "Agents" },
    ]);
    expect(sections.map((s) => s.group)).toEqual(["Agents", "Admin"]);
  });
});

describe("isGroupOpen", () => {
  it("always opens the group of the current page, even over a stored false", () => {
    expect(isGroupOpen("Admin", { stored: false, currentGroup: "Admin" })).toBe(true);
    expect(isGroupOpen("Agents", { stored: false, currentGroup: "Agents" })).toBe(true);
  });

  it("uses the stored choice for other groups", () => {
    expect(isGroupOpen("Agents", { stored: false, currentGroup: "Quality" })).toBe(false);
    expect(isGroupOpen("Admin", { stored: true, currentGroup: "Quality" })).toBe(true);
  });

  it("falls back to the defaults: Platform and Admin closed, the rest open", () => {
    for (const group of NAV_GROUPS) {
      const expected = !DEFAULT_CLOSED_GROUPS.includes(group);
      expect(isGroupOpen(group, { stored: undefined, currentGroup: undefined }), group).toBe(
        expected,
      );
    }
  });

  it("ignores a stored value that is not a boolean", () => {
    expect(isGroupOpen("Agents", { stored: "no" })).toBe(true);
    expect(isGroupOpen("Admin", { stored: 1, currentGroup: undefined })).toBe(false);
    expect(isGroupOpen("Platform", { stored: null })).toBe(false);
  });
});

describe("groupOfPath", () => {
  const sections = groupNavItems(buildAppNavItems());
  const items = buildAppNavItems();

  it("finds the group of the selected entry", () => {
    expect(groupOfPath(sections, selectedNavTo(items, "/map"))).toBe("Agents");
    expect(groupOfPath(sections, selectedNavTo(items, "/admin/identity"))).toBe("Admin");
    expect(groupOfPath(sections, selectedNavTo(items, "/deploy"))).toBe("Platform");
  });

  it("tells nested paths apart", () => {
    expect(groupOfPath(sections, selectedNavTo(items, "/recommendations/find"))).toBe("Agents");
    expect(groupOfPath(sections, selectedNavTo(items, "/recommendations"))).toBe("Quality");
    expect(groupOfPath(sections, selectedNavTo(items, "/recommendations/abc"))).toBe("Quality");
    expect(groupOfPath(sections, selectedNavTo(items, "/catalog/review-queue"))).toBe(
      "Review & curation",
    );
  });

  it("compares bases when an entry carries a query string", () => {
    const withQuery = groupNavItems([{ to: "/x?tab=1", label: "X", group: "Reports" }]);
    expect(groupOfPath(withQuery, "/x")).toBe("Reports");
  });

  it("returns undefined when nothing is selected", () => {
    expect(groupOfPath(sections, undefined)).toBeUndefined();
    expect(groupOfPath(sections, "/nowhere")).toBeUndefined();
  });
});

describe("useNavGroupStore", () => {
  // `setState` on a persisted store writes through, so reset the state first, then the storage.
  beforeEach(() => {
    useNavGroupStore.setState({ choices: {} });
    window.localStorage.clear();
  });
  afterEach(() => {
    useNavGroupStore.setState({ choices: {} });
    window.localStorage.clear();
  });

  it("uses the documented storage key and starts with no choices", () => {
    expect(NAV_GROUP_STORAGE_KEY).toBe("ns.nav-groups");
    expect(useNavGroupStore.getState().choices).toEqual({});
  });

  it("writes nothing on rehydrate, only when setOpen is called", async () => {
    await useNavGroupStore.persist.rehydrate();
    expect(window.localStorage.length).toBe(0);
    useNavGroupStore.getState().setOpen("Admin", true);
    expect(window.localStorage.length).toBe(1);
    const stored = JSON.parse(window.localStorage.getItem(NAV_GROUP_STORAGE_KEY) ?? "{}") as {
      state?: Record<string, unknown>;
    };
    expect(stored.state).toEqual({ choices: { Admin: true } });
  });

  it("restores the choices over a simulated reload", async () => {
    useNavGroupStore.getState().setOpen("Agents", false);
    useNavGroupStore.getState().setOpen("Platform", true);
    const saved = window.localStorage.getItem(NAV_GROUP_STORAGE_KEY) ?? "";
    useNavGroupStore.setState({ choices: {} });
    window.localStorage.setItem(NAV_GROUP_STORAGE_KEY, saved);
    await useNavGroupStore.persist.rehydrate();
    expect(useNavGroupStore.getState().choices).toEqual({ Agents: false, Platform: true });
  });

  it("restores the choices after a module reload", async () => {
    useNavGroupStore.getState().setOpen("Quality", false);
    vi.resetModules();
    const fresh = await import("./navGroupStore");
    expect(fresh.useNavGroupStore.getState().choices).toEqual({ Quality: false });
  });

  it("drops unknown group names and non-boolean values", async () => {
    window.localStorage.setItem(
      NAV_GROUP_STORAGE_KEY,
      JSON.stringify({
        state: { choices: { Agents: false, Nope: true, Admin: "yes", Quality: 1, Platform: true } },
        version: 0,
      }),
    );
    await useNavGroupStore.persist.rehydrate();
    expect(useNavGroupStore.getState().choices).toEqual({ Agents: false, Platform: true });
  });

  it.each([
    ["an array", JSON.stringify({ state: { choices: [true] }, version: 0 })],
    ["a string", JSON.stringify({ state: { choices: "open" }, version: 0 })],
    ["null", JSON.stringify({ state: { choices: null }, version: 0 })],
    ["null state", JSON.stringify({ state: null, version: 0 })],
    ["a bare array", JSON.stringify([1, 2])],
    ["malformed JSON", "{not json"],
  ])("gives no choices for %s without throwing", async (_name, raw) => {
    window.localStorage.setItem(NAV_GROUP_STORAGE_KEY, raw);
    await expect(useNavGroupStore.persist.rehydrate()).resolves.not.toThrow();
    expect(useNavGroupStore.getState().choices).toEqual({});
  });
});
