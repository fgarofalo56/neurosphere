import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { NAV_ICON_NAMES } from "../../../design-system";
import { NAV_GROUPS, type NavItem } from "../../navigation";
import type { ShellModel } from "../contract";
import { NAV_GROUP_ICONS, navGroupIcon } from "./navIcons";
import { PALETTE_LIMIT, PagePalette, searchPages } from "./PagePalette";

afterEach(cleanup);

const ITEMS: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/dashboards/cost", label: "Cost dashboard", group: "Cost & usage" },
  { to: "/map", label: "Map", group: "Agents" },
  { to: "/map/table", label: "Map table", group: "Agents" },
  { to: "/admin/sources/connectors", label: "Connectors", group: "Admin" },
  { to: "/reports", label: "Reports", group: "Reports" },
];

describe("searchPages", () => {
  it("ranks a label prefix first, then a word prefix, then a substring or group match", () => {
    expect(searchPages(ITEMS, "map").map((i) => i.label)).toEqual(["Map", "Map table"]);
    expect(searchPages(ITEMS, "table").map((i) => i.label)).toEqual(["Map table"]);
    expect(searchPages(ITEMS, "nnect").map((i) => i.label)).toEqual(["Connectors"]);
    expect(searchPages(ITEMS, "admin").map((i) => i.label)).toEqual(["Connectors"]);
    expect(searchPages(ITEMS, "  COST ").map((i) => i.label)).toEqual(["Cost dashboard"]);
    expect(searchPages(ITEMS, "zzz")).toEqual([]);
  });

  it("lists pages in model order for an empty query, capped", () => {
    expect(searchPages(ITEMS, "")).toEqual(ITEMS.slice(0, PALETTE_LIMIT));
    expect(searchPages(ITEMS, "", 2)).toEqual(ITEMS.slice(0, 2));
  });

  it("only ever returns entries of the list it is given (the visible model items)", () => {
    const visible = ITEMS.filter((i) => i.group !== "Admin");
    expect(searchPages(visible, "conn")).toEqual([]);
  });
});

describe("navIcons", () => {
  it("maps every navigation group to a design-system icon name", () => {
    for (const group of NAV_GROUPS) {
      expect(NAV_ICON_NAMES).toContain(NAV_GROUP_ICONS[group]);
    }
    expect(navGroupIcon(undefined)).toBe("pages");
  });
});

describe("PagePalette", () => {
  function model(): ShellModel {
    return {
      items: ITEMS,
      sections: [],
      selectedTo: undefined,
      currentGroup: undefined,
      access: { known: true, roles: [], permissions: new Set<string>() },
      permissions: new Set<string>(),
      domainId: "d:1",
      compact: false,
    };
  }

  function Host() {
    const [open, setOpen] = useState(true);
    return <PagePalette model={model()} open={open} onOpenChange={setOpen} />;
  }

  it("finds a visible page by name and opens it with Enter, keeping the domain", async () => {
    const router = createMemoryRouter(
      [
        { path: "/", element: <Host /> },
        { path: "*", element: <p>elsewhere</p> },
      ],
      { initialEntries: ["/"] },
    );
    render(<RouterProvider router={router} />);
    const user = userEvent.setup();
    const field = await screen.findByRole("combobox", { name: "Page name" });
    await user.type(field, "table");
    const options = screen.getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Map tableAgents"]);
    expect(field.getAttribute("aria-activedescendant")).toBe(options[0]?.id);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/map/table"));
    expect(router.state.location.search).toBe("?domain_id=d%3A1");
  });

  it("moves the active option with the arrow keys and says when nothing matches", async () => {
    const router = createMemoryRouter([{ path: "/", element: <Host /> }], {
      initialEntries: ["/"],
    });
    render(<RouterProvider router={router} />);
    const user = userEvent.setup();
    const field = await screen.findByRole("combobox", { name: "Page name" });
    await user.type(field, "map");
    await user.keyboard("{ArrowDown}");
    const options = screen.getAllByRole("option");
    expect(options[1]?.getAttribute("aria-selected")).toBe("true");
    await user.keyboard("{ArrowDown}");
    expect(screen.getAllByRole("option")[0]?.getAttribute("aria-selected")).toBe("true");
    await user.clear(field);
    await user.type(field, "zzz");
    expect(screen.getByRole("status").textContent).toBe("No page matches.");
  });
});
