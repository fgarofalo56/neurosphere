import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { reloadStoredTheme, useThemeStore } from "../design-system";
import { NAV_GROUP_STORAGE_KEY, useNavGroupStore } from "./navGroupStore";
import { NAV_GROUPS, type NavItem } from "./navigation";
import { accountWith, domainEntry, renderShell, stubResizeObserver } from "./test-support";
import { buildAppNavItems } from "./workspaceNav";

/** PRP-140 item 2: collapsible navigation groups (disclosure buttons) in the shell. */

beforeAll(stubResizeObserver);
beforeEach(() => {
  resetNavState();
});
afterEach(() => {
  cleanup();
  window.matchMedia = originalMatchMedia;
  resetNavState();
  reloadStoredTheme();
});

const originalMatchMedia = window.matchMedia;

function resetNavState(): void {
  // State first: setState on a persisted store writes through to localStorage.
  useNavGroupStore.setState({ choices: {} });
  window.localStorage.clear();
}

const ITEMS: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/page", label: "Some page", group: "Quality" },
  { to: "/other", label: "Other page", group: "Quality" },
  { to: "/plat", label: "Platform page", group: "Platform" },
  { to: "/adm", label: "Admin page", group: "Admin" },
  { to: "/ungrouped", label: "Loose page" },
];

const EXTRA_ROUTES = ["page", "other", "plat", "adm", "ungrouped"].map((path) => ({
  path,
  element: <p>{path}</p>,
}));

function renderNav(path = "/page", items: readonly NavItem[] = ITEMS) {
  const view = renderShell({
    account: accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]),
    respond: () => new Response(JSON.stringify({ items: [domainEntry("d:1", "One")] })),
    path,
    routes: { extraRoutes: EXTRA_ROUTES, navItems: items },
  });
  return { ...view, nav: screen.getByRole("navigation", { name: "Primary" }) };
}

function header(nav: HTMLElement, name: string): HTMLElement {
  return within(nav).getByRole("button", { name });
}

function stubNarrow(): void {
  window.matchMedia = ((query: string) => ({
    matches: true,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}

describe("collapsible navigation groups", () => {
  it("opens and closes a group with Enter and Space, announcing the state", async () => {
    const { nav } = renderNav();
    const user = userEvent.setup();
    const platform = header(nav, "Platform");
    expect(platform).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).queryByRole("link", { name: "Platform page" })).toBeNull();
    platform.focus();
    await user.keyboard("{Enter}");
    expect(platform).toHaveAttribute("aria-expanded", "true");
    expect(within(nav).getByRole("link", { name: "Platform page" })).toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(platform).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).queryByRole("link", { name: "Platform page" })).toBeNull();
    await user.keyboard(" ");
    expect(platform).toHaveAttribute("aria-expanded", "true");
    await user.keyboard(" ");
    expect(platform).toHaveAttribute("aria-expanded", "false");
  });

  it("toggles on click", async () => {
    const { nav } = renderNav();
    const user = userEvent.setup();
    await user.click(header(nav, "Overview"));
    expect(header(nav, "Overview")).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).queryByRole("link", { name: "Home" })).toBeNull();
    await user.click(header(nav, "Overview"));
    expect(within(nav).getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("sets aria-controls only while open, pointing at an existing element", async () => {
    const { nav } = renderNav();
    const user = userEvent.setup();
    const platform = header(nav, "Platform");
    expect(platform).not.toHaveAttribute("aria-controls");
    await user.click(platform);
    const id = platform.getAttribute("aria-controls");
    expect(id).not.toBeNull();
    const list = document.getElementById(id ?? "");
    expect(list).not.toBeNull();
    expect(within(list as HTMLElement).getByRole("link", { name: "Platform page" })).toBeVisible();
    await user.click(platform);
    expect(platform).not.toHaveAttribute("aria-controls");
    expect(document.getElementById(id ?? "")).toBeNull();
  });

  it("wraps each group in a role=group named by its header button", () => {
    const { nav } = renderNav();
    for (const name of ["Overview", "Quality", "Platform", "Admin"]) {
      const group = within(nav).getByRole("group", { name });
      expect(group).toContainElement(header(nav, name));
      expect(header(nav, name).getAttribute("type")).toBe("button");
    }
    // The chevron is decorative: the accessible name is exactly the group name.
    expect(header(nav, "Quality").querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("adds nothing to the heading outline and renders ungrouped entries without a header", () => {
    const { nav } = renderNav();
    const headings = screen.queryAllByRole("heading", { hidden: true }).map((h) => h.textContent);
    for (const group of NAV_GROUPS) expect(headings).not.toContain(group);
    expect(nav.querySelector("h1, h2, h3, h4, h5, h6, [role=heading]")).toBeNull();
    expect(within(nav).getByRole("link", { name: "Loose page" })).toBeInTheDocument();
    expect(nav.querySelectorAll("button[data-nav-group]")).toHaveLength(4);
  });

  it("starts with Platform and Admin closed and the rest open on a first visit", () => {
    const { nav } = renderNav("/");
    expect(header(nav, "Overview")).toHaveAttribute("aria-expanded", "true");
    expect(header(nav, "Quality")).toHaveAttribute("aria-expanded", "true");
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "false");
    expect(header(nav, "Admin")).toHaveAttribute("aria-expanded", "false");
    expect(window.localStorage.getItem(NAV_GROUP_STORAGE_KEY)).toBeNull();
  });

  it("shows nine headers in order for an Admin with config.manage, Platform and Admin closed", async () => {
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
    const headers = Array.from(nav.querySelectorAll("button[data-nav-group]"));
    expect(headers.map((h) => h.getAttribute("data-nav-group"))).toEqual([...NAV_GROUPS]);
    expect(header(nav, "Admin")).toHaveAttribute("aria-expanded", "false");
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "false");
    expect(header(nav, "Agents")).toHaveAttribute("aria-expanded", "true");
  });

  it("forces the current page's group open over a stored false and ignores toggles on it", async () => {
    useNavGroupStore.setState({ choices: { Quality: false } });
    window.localStorage.clear();
    const { nav } = renderNav("/page");
    const user = userEvent.setup();
    const quality = header(nav, "Quality");
    expect(quality).toHaveAttribute("aria-expanded", "true");
    expect(quality).toHaveAttribute("aria-disabled", "true");
    expect(quality).not.toBeDisabled();
    expect(header(nav, "Overview")).not.toHaveAttribute("aria-disabled");
    await user.click(quality);
    quality.focus();
    expect(quality).toHaveFocus();
    await user.keyboard("{Enter}");
    await user.keyboard(" ");
    expect(quality).toHaveAttribute("aria-expanded", "true");
    expect(within(nav).getByRole("link", { name: "Some page" })).toBeInTheDocument();
    expect(window.localStorage.getItem(NAV_GROUP_STORAGE_KEY)).toBeNull();
    expect(useNavGroupStore.getState().choices).toEqual({ Quality: false });
  });

  it("opens the target group when navigating by link and by Back", async () => {
    const { nav, router } = renderNav("/page");
    const user = userEvent.setup();
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "false");
    await act(async () => {
      await router.navigate("/plat");
    });
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "true");
    expect(header(nav, "Platform")).toHaveAttribute("aria-disabled", "true");
    expect(header(nav, "Quality")).not.toHaveAttribute("aria-disabled");
    // A link elsewhere: Admin opens when the page changes to it.
    await act(async () => {
      await router.navigate("/adm");
    });
    expect(header(nav, "Admin")).toHaveAttribute("aria-expanded", "true");
    // Platform is no longer current and falls back to the default (closed).
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "false");
    await act(async () => {
      await router.navigate(-1);
    });
    expect(header(nav, "Platform")).toHaveAttribute("aria-expanded", "true");
    await user.click(within(nav).getByRole("link", { name: "Some page" }));
    expect(header(nav, "Quality")).toHaveAttribute("aria-disabled", "true");
    expect(window.localStorage.getItem(NAV_GROUP_STORAGE_KEY)).toBeNull();
  });

  it("restores a persisted choice on remount", async () => {
    const first = renderNav("/page");
    const user = userEvent.setup();
    await user.click(header(first.nav, "Overview"));
    await user.click(header(first.nav, "Platform"));
    expect(JSON.parse(window.localStorage.getItem(NAV_GROUP_STORAGE_KEY) ?? "{}")).toMatchObject({
      state: { choices: { Overview: false, Platform: true } },
    });
    cleanup();
    await useNavGroupStore.persist.rehydrate();
    const second = renderNav("/page");
    expect(header(second.nav, "Overview")).toHaveAttribute("aria-expanded", "false");
    expect(header(second.nav, "Platform")).toHaveAttribute("aria-expanded", "true");
  });

  it("ignores a corrupt stored value", async () => {
    window.localStorage.setItem(
      NAV_GROUP_STORAGE_KEY,
      JSON.stringify({ state: { choices: { Overview: "no", Nope: false, Admin: 1 } }, version: 0 }),
    );
    await useNavGroupStore.persist.rehydrate();
    const { nav } = renderNav("/page");
    expect(header(nav, "Overview")).toHaveAttribute("aria-expanded", "true");
    expect(header(nav, "Admin")).toHaveAttribute("aria-expanded", "false");
  });

  it("marks the current link when its entry appears only after permissions load", async () => {
    // The entry is hidden on the first render, so the nav starts with nothing selected. The
    // drawer must still be controlled then, or Fluent ignores the selection that follows.
    renderShell({
      account: accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]),
      respond: () =>
        new Response(
          JSON.stringify({
            items: [domainEntry("d:1", "One", "catalog", ["data.read", "config.manage"])],
          }),
        ),
      path: "/plat",
      routes: {
        extraRoutes: EXTRA_ROUTES,
        navItems: ITEMS.map((i) => (i.to === "/plat" ? { ...i, permission: "config.manage" } : i)),
      },
    });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).queryByRole("link", { name: "Platform page" })).toBeNull();
    const link = await within(nav).findByRole("link", { name: "Platform page" });
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("does not render a group with no visible entry", () => {
    const { nav } = renderNav("/page", [
      { to: "/page", label: "Some page", group: "Quality" },
      { to: "/adm", label: "Admin page", group: "Admin", roles: ["Admin"] },
    ]);
    expect(within(nav).queryByRole("button", { name: "Admin" })).toBeNull();
    expect(within(nav).queryByRole("group", { name: "Admin" })).toBeNull();
    expect(within(nav).getByRole("button", { name: "Quality" })).toBeInTheDocument();
  });

  it("keeps focus on the header after its group closes", async () => {
    const { nav } = renderNav("/page");
    const user = userEvent.setup();
    const overview = header(nav, "Overview");
    overview.focus();
    await user.keyboard("{Enter}");
    expect(overview).toHaveAttribute("aria-expanded", "false");
    expect(overview).toHaveFocus();
  });

  it.each(["ops-console", "enterprise-fluent"] as const)(
    "works the same in the %s UI style",
    async (style) => {
      useThemeStore.getState().setStyle(style);
      const { nav } = renderNav("/page");
      const user = userEvent.setup();
      const platform = header(nav, "Platform");
      expect(platform).toHaveAttribute("aria-expanded", "false");
      await user.click(platform);
      expect(platform).toHaveAttribute("aria-expanded", "true");
      expect(within(nav).getByRole("link", { name: "Platform page" })).toBeInTheDocument();
      expect(header(nav, "Quality")).toHaveAttribute("aria-disabled", "true");
    },
  );

  it("in the narrow overlay a header click keeps the drawer open and a link click closes it", async () => {
    stubNarrow();
    renderShell({
      account: accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]),
      respond: () => new Response(JSON.stringify({ items: [domainEntry("d:1", "One")] })),
      path: "/page",
      routes: { extraRoutes: EXTRA_ROUTES, navItems: ITEMS },
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    const nav = await screen.findByRole("navigation", { name: "Primary" }, { timeout: 3000 });
    await user.click(within(nav).getByRole("button", { name: "Platform", hidden: true }));
    expect(within(nav).getByRole("button", { name: "Platform", hidden: true })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("navigation", { name: "Primary", hidden: true })).toBeInTheDocument();
    await user.click(within(nav).getByRole("link", { name: "Platform page", hidden: true }));
    await waitFor(() => {
      expect(screen.queryByRole("navigation", { name: "Primary", hidden: true })).toBeNull();
    });
  });
});
