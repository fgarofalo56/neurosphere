import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, vi, describe, expect, it } from "vitest";
import { useNavGroupStore } from "./navGroupStore";
import {
  NAV_GROUPS,
  groupNavItems,
  isNavItemVisible,
  selectedNavTo,
  type NavItem,
} from "./navigation";
import {
  THEME_PACKS,
  defaultPack,
  reloadStoredTheme,
  useThemeStore,
  type ThemePack,
} from "../design-system";
import { accountWith, domainEntry, renderShell, stubResizeObserver } from "./test-support";
import { buildAppNavItems } from "./workspaceNav";

/**
 * PRP-142 item 12: these tests exercise the shared chrome and the one navigation model
 * (AllPagesNav, skip link, sandbox entry, domain handling) through the contract shell, which
 * draws the navigation inline. Each layout's own drawing (rail, top bar and sheet, task rail) is
 * covered by its tests under `layouts/<id>/` and by the browser specs.
 */
vi.mock("./layouts/briefing", async () => {
  const { PlaceholderShell } = await import("./layouts/shared/PlaceholderShell");
  return {
    briefingLayoutModule: {
      Shell: PlaceholderShell,
      Home: () => <h1>NeuroSphere</h1>,
      ready: true,
    },
  };
});

beforeAll(stubResizeObserver);
afterEach(() => {
  cleanup();
  useNavGroupStore.setState({ choices: {} });
  window.localStorage.clear();
  reloadStoredTheme();
});

const EXISTING_LINKS = [
  "Cost dashboard",
  "Reconciliation",
  "Actions",
  "Review",
  "Quality",
  "Recommendations",
  "Reports",
  "Map",
  "Map table",
  "Trace replay",
];

/** What a Viewer holds in a domain: every permission a Viewer-visible entry needs. */
const VIEWER_PERMISSIONS = ["data.read", "grant.read", "govpolicy.read"];

function emptyList(): Response {
  return new Response(
    JSON.stringify({ items: [domainEntry("d:1", "One", "catalog", VIEWER_PERMISSIONS)] }),
    { status: 200 },
  );
}

function renderRealNav(roles: readonly string[]) {
  return renderShell({
    account: accountWith(`home-${crypto.randomUUID()}`, roles),
    respond: emptyList,
    path: "/",
    routes: { navItems: buildAppNavItems(), extraRoutes: [] },
  });
}

/** Permission-gated entries appear only once the domains and the derived access are known. */
async function loaded(): Promise<HTMLElement> {
  const nav = screen.getByRole("navigation", { name: "Primary" });
  await within(nav).findByRole("link", { name: "Cost dashboard" });
  return nav;
}

describe("app shell", () => {
  it("has a Primary navigation landmark with every existing link name", async () => {
    renderRealNav(["Viewer"]);
    const nav = await loaded();
    for (const name of [...EXISTING_LINKS, "Home"]) {
      expect(within(nav).getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
  });

  it("groups the links under the section labels, in order", async () => {
    renderRealNav(["Viewer"]);
    const nav = await loaded();
    const groups = within(nav).getAllByRole("group");
    expect(groups.map((g) => g.getAttribute("aria-labelledby") !== null)).not.toContain(false);
    // Each group is labelled by its header button (not a heading).
    const labels = groups.map((g) => within(g).getAllByRole("button")[0]?.textContent);
    // A Viewer holds no permission for any Platform or Admin entry, so those groups are absent.
    expect(labels).toEqual(NAV_GROUPS.filter((g) => g !== "Platform" && g !== "Admin"));
    const names = (group: string) =>
      within(within(nav).getByRole("group", { name: group }))
        .getAllByRole("link")
        .map((a) => a.textContent);
    expect(names("Cost & usage")).toEqual([
      "Cost dashboard",
      "Latency dashboard",
      "Coverage dashboard",
      "Reconciliation",
      "Forecast",
      "Chargeback",
      "Federation",
    ]);
    expect(names("Agents")).toEqual([
      "Map",
      "Map table",
      "Trace replay",
      "Catalog",
      "Data access",
      "Find an agent",
    ]);
    expect(names("Quality")).toEqual([
      "Quality",
      "Recommendations",
      "Evaluation results",
      "Product metrics",
    ]);
    expect(names("Review & curation")).toEqual(["Review", "Actions"]);
    expect(names("Governance")).toEqual([
      "Gateways",
      "Publication",
      "Policies",
      "Violations",
      "Policy exceptions",
      "Enforcement",
      "Incidents",
      "Attestations",
      "Attestation campaigns",
      "Agent and model cards",
    ]);
    expect(names("Reports")).toEqual(["Reports"]);
  });

  it("shows all nine group headers, in order, to an Admin who holds config.manage", async () => {
    renderShell({
      account: accountWith(`home-${crypto.randomUUID()}`, ["Admin"]),
      respond: () =>
        new Response(
          JSON.stringify({
            items: [domainEntry("d:1", "One", "catalog", ["data.read", "config.manage"])],
          }),
        ),
      path: "/",
      routes: { navItems: buildAppNavItems(), extraRoutes: [] },
    });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    await waitFor(() => {
      expect(nav.querySelectorAll("button[data-nav-group]")).toHaveLength(NAV_GROUPS.length);
    });
    const names = Array.from(nav.querySelectorAll("button[data-nav-group]")).map(
      (b) => b.textContent,
    );
    expect(names).toEqual([...NAV_GROUPS]);
    expect(within(nav).getAllByRole("group")).toHaveLength(NAV_GROUPS.length);
  });

  it("does not add group labels to the page heading outline", () => {
    renderRealNav(["Viewer"]);
    const headings = screen.getAllByRole("heading").map((h) => h.textContent);
    expect(headings).toEqual(["NeuroSphere"]);
  });

  it("shows the wordmark (mark plus real text) and the role in the header, with no empty logo box", () => {
    renderRealNav(["Viewer"]);
    const banner = screen.getByRole("banner");
    expect(within(banner).getByText("NeuroSphere")).toBeInTheDocument();
    expect(banner.querySelector("[data-slot='neurosphere-mark']")).not.toBeNull();
    // The default pack ships no logo: nothing (not a dashed placeholder) renders.
    expect(banner.querySelector("[data-slot='logo']")).toBeNull();
    expect(within(banner).getByRole("button", { name: "Account: Viewer" })).toBeInTheDocument();
  });

  it("shows an agency pack logo beside the mark", () => {
    const packs = THEME_PACKS as unknown as Record<string, ThemePack>;
    packs["logo-test"] = {
      ...defaultPack,
      id: "logo-test",
      logos: {
        ...defaultPack.logos,
        header: {
          asset: {
            src: "/agency.svg",
            mimeType: "image/svg+xml",
            byteSize: 100,
            width: 40,
            height: 40,
          },
          altText: "Agency seal",
        },
      },
    } as ThemePack;
    try {
      useThemeStore.setState({ packId: "logo-test" });
      renderRealNav(["Viewer"]);
      const banner = screen.getByRole("banner");
      expect(banner.querySelector("[data-slot='logo']")).not.toBeNull();
      expect(within(banner).getByRole("img", { name: "Agency seal" })).toBeInTheDocument();
      expect(within(banner).getByText("NeuroSphere")).toBeInTheDocument();
    } finally {
      delete packs["logo-test"];
    }
  });

  it("offers a Layout radio group (no UI style group) that switches without a request", async () => {
    const { fetchImpl } = renderRealNav(["Viewer"]);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Account: Viewer" }));
    const consoleRadio = await screen.findByRole("menuitemradio", { name: "Console" });
    expect(screen.getByRole("menuitemradio", { name: "Briefing" })).toBeInTheDocument();
    expect(screen.getByRole("menuitemradio", { name: "Map" })).toBeInTheDocument();
    expect(screen.queryByText("UI style")).toBeNull();
    const before = fetchImpl.mock.calls.length;
    await user.click(consoleRadio);
    expect(useThemeStore.getState().layoutId).toBe("console");
    expect(useThemeStore.getState().styleId).toBe("ops-console");
    expect(fetchImpl.mock.calls.length).toBe(before);
  });

  it("hides workspace entries the derived roles do not suggest, and keeps the rest", async () => {
    renderRealNav(["Viewer"]);
    const nav = await loaded();
    expect(await within(nav).findByRole("link", { name: "Viewer" })).toBeInTheDocument();
    for (const hidden of ["Admin", "Steward", "Auditor", "Analyst"]) {
      expect(within(nav).queryByRole("link", { name: hidden })).toBeNull();
    }
    expect(within(nav).getByRole("link", { name: "Actions" })).toBeInTheDocument();
  });

  it("has a skip link that moves focus to main", async () => {
    renderRealNav(["Viewer"]);
    const user = userEvent.setup();
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    expect(skip.getAttribute("href")).toBe("#main-content");
    await user.keyboard("{Enter}");
    const main = screen.getByRole("main");
    expect(main.id).toBe("main-content");
    expect(main).toHaveFocus();
  });

  it("mounts the CopilotDock exactly once", () => {
    renderRealNav(["Viewer"]);
    expect(screen.getAllByRole("button", { name: "Open assistant" })).toHaveLength(1);
  });

  it("marks the entry for the current page", async () => {
    renderShell({
      account: accountWith("home-x", ["Viewer"]),
      respond: emptyList,
      path: "/map/table",
      routes: {
        navItems: buildAppNavItems(),
        extraRoutes: [{ path: "map/table", element: <p>t</p> }],
      },
    });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(await within(nav).findByRole("link", { name: "Map table" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Map" })).toHaveAttribute("aria-current", "false");
  });
});

describe("navigation model", () => {
  const items: NavItem[] = [
    { to: "/a", label: "A", group: "Reports" },
    { to: "/b", label: "B" },
    { to: "/c", label: "C", group: "Overview", roles: ["Admin"] },
    { to: "/d", label: "D", group: "Overview", permission: "action.execute" },
  ];

  it("hides entries by role and by permission", () => {
    const none = { roles: [], permissions: new Set<string>() } as const;
    expect(isNavItemVisible(items[0]!, none)).toBe(true);
    expect(isNavItemVisible(items[2]!, none)).toBe(false);
    expect(isNavItemVisible(items[2]!, { ...none, roles: ["Admin"] })).toBe(true);
    expect(isNavItemVisible(items[3]!, none)).toBe(false);
    expect(isNavItemVisible(items[3]!, { ...none, permissions: new Set(["action.execute"]) })).toBe(
      true,
    );
  });

  it("orders ungrouped first, then groups in the fixed order, dropping empty ones", () => {
    const sections = groupNavItems(items);
    expect(sections.map((s) => s.group)).toEqual([undefined, "Overview", "Reports"]);
  });

  it("picks the longest matching path as selected", () => {
    const nav: NavItem[] = [
      { to: "/", label: "Home" },
      { to: "/map", label: "Map" },
      { to: "/map/table", label: "Map table" },
    ];
    expect(selectedNavTo(nav, "/map/table")).toBe("/map/table");
    expect(selectedNavTo(nav, "/map")).toBe("/map");
    expect(selectedNavTo(nav, "/")).toBe("/");
    expect(selectedNavTo(nav, "/other")).toBeUndefined();
  });

  it("hides a permission-gated entry in the shell until the domains are known", () => {
    renderShell({
      account: accountWith("home-p", ["Viewer"]),
      respond: emptyList,
      path: "/",
      routes: {
        navItems: [
          { to: "/", label: "Home" },
          { to: "/x", label: "Gated", permission: "action.execute" },
        ],
      },
    });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).queryByRole("link", { name: "Gated" })).toBeNull();
  });
});

describe("user menu theme pickers", () => {
  it("offers labelled mode and pack radios and applies the choice", async () => {
    const user = userEvent.setup();
    renderRealNav(["Viewer"]);
    await user.click(screen.getByRole("button", { name: /^Account:/ }));
    const dark = await screen.findByRole("menuitemradio", { name: "Dark" });
    expect(screen.getByRole("menuitemradio", { name: "Light" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await user.click(dark);
    expect(useThemeStore.getState().themeName).toBe("dark");
    await user.click(screen.getByRole("button", { name: /^Account:/ }));
    await user.click(await screen.findByRole("menuitemradio", { name: "Sample Agency" }));
    expect(useThemeStore.getState().packId).toBe("sample-agency");
    expect(screen.getByRole("switch", { name: /sandbox/i })).toBeInTheDocument();
  });
});
