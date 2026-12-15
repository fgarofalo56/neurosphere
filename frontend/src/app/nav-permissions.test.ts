import { describe, expect, it } from "vitest";
import { ADMIN_AREAS } from "../features/admin/shared/areas";
import { derivedAccessOf } from "./derivedAccess";
import { isNavItemVisible, type NavItem } from "./navigation";
import { buildAppNavItems } from "./workspaceNav";

/**
 * Issue 540: navigation is gated by derived permissions (the permission the entry's primary API
 * call requires), never by raw token role claims, so no entry is shown whose API answers 403.
 */
const EXPECTED: Readonly<Record<string, string>> = {
  "/audit": "audit.read",
  "/compliance": "evidence.read",
  "/governance/trail": "audit.read",
  "/interactions": "interaction.read",
  "/catalog/review-queue": "catalog.curate",
  "/actions": "data.read",
  "/review": "data.read",
};

function byPath(items: readonly NavItem[]): Map<string, NavItem> {
  return new Map(items.map((i) => [i.to.split("?")[0] ?? i.to, i]));
}

describe("nav permission gates", () => {
  const items = buildAppNavItems();

  it.each(Object.entries(EXPECTED))("%s needs %s", (path, permission) => {
    const found = byPath(items).get(path);
    expect(found, path).toBeDefined();
    expect(found?.permission).toBe(permission);
    expect(found?.roles).toBeUndefined();
  });

  it("only the workspace entries are gated by role; every other entry but Home has a permission", () => {
    const roleGated = items.filter((i) => i.roles !== undefined).map((i) => i.to);
    expect(roleGated.sort()).toEqual(
      [
        "/workspaces/viewer",
        "/workspaces/analyst",
        "/workspaces/steward",
        "/workspaces/admin",
        "/workspaces/auditor",
      ].sort(),
    );
    const open = items.filter((i) => i.roles === undefined && i.permission === undefined);
    expect(open.map((i) => i.to)).toEqual(["/"]);
  });

  it("every admin area names the permission its API needs, and none is gated by role", () => {
    for (const area of ADMIN_AREAS) {
      expect(area.permission, area.id).toMatch(/^[a-z]+\.[a-z]+$/);
    }
    const audit = ADMIN_AREAS.find((a) => a.id === "audit");
    expect(audit?.permission).toBe("audit.read");
    const adminItems = items.filter((i) => i.group === "Admin");
    expect(adminItems).toHaveLength(ADMIN_AREAS.length);
    expect(adminItems.every((i) => i.roles === undefined && i.permission !== undefined)).toBe(true);
  });

  it("an admin without audit.read does not see the audit entries; an owner does", () => {
    const admin = {
      roles: [],
      permissions: new Set(["data.read", "config.manage", "policy.manage"]),
    } as const;
    const owner = {
      roles: [],
      permissions: new Set([...admin.permissions, "audit.read", "evidence.read", "catalog.curate"]),
    } as const;
    for (const path of ["/audit", "/compliance", "/governance/trail", "/catalog/review-queue"]) {
      const item = byPath(items).get(path);
      expect(item, path).toBeDefined();
      expect(isNavItemVisible(item as NavItem, admin), path).toBe(false);
      expect(isNavItemVisible(item as NavItem, owner), path).toBe(true);
    }
  });
});

describe("derivedAccessOf", () => {
  it("is unknown for no body and for a body that is not a /me/access answer", () => {
    expect(derivedAccessOf(undefined).known).toBe(false);
    expect(derivedAccessOf({ roles: [] }).known).toBe(false);
  });

  it("maps the server roles to display roles and keeps the permissions", () => {
    const access = derivedAccessOf({
      permissions: ["audit.read", "data.read"],
      roles: [
        { role: "security_auditor" },
        { role: "domain_steward" },
        { role: "admin" },
        { role: "interaction_investigator" },
      ],
    });
    expect(access.known).toBe(true);
    expect(access.roles).toEqual(["Steward", "Admin", "Auditor"]);
    expect(access.permissions.has("audit.read")).toBe(true);
  });
});
