import { describe, expect, it } from "vitest";
import { NS_ROLES, type NsRole } from "../../auth/roles";
import { ROLE_TILES, countText, tileHref, tilesForRoles } from "./data";

describe("role to tile mapping", () => {
  it("is explicit per role", () => {
    expect(ROLE_TILES).toEqual({
      Viewer: ["cost", "map", "reports"],
      Analyst: ["cost", "awaiting", "map", "reports"],
      Auditor: ["cost", "review", "map", "reports"],
      Steward: ["cost", "review", "awaiting", "map", "reports"],
      Admin: ["cost", "review", "awaiting", "map", "reports"],
    });
    expect(Object.keys(ROLE_TILES).sort()).toEqual([...NS_ROLES].sort());
  });

  it("unions roles, keeps display order and defaults to the Viewer set", () => {
    expect(tilesForRoles([])).toEqual(ROLE_TILES.Viewer);
    expect(tilesForRoles(["Auditor", "Analyst"] satisfies NsRole[])).toEqual([
      "cost",
      "review",
      "awaiting",
      "map",
      "reports",
    ]);
  });
});

describe("pure helpers", () => {
  it("shows N+ only when a next page exists", () => {
    expect(countText({ items: [1, 2], next_cursor: "x" })).toBe("2+");
    expect(countText({ items: [1, 2], next_cursor: null })).toBe("2");
    expect(countText({ items: [] })).toBe("0");
  });

  it("links carry domain_id", () => {
    expect(tileHref("review", "a:b")).toBe("/review?domain_id=a%3Ab");
  });
});
