import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, vi, describe, expect, it } from "vitest";
import { useNavGroupStore } from "./navGroupStore";
import type { NavItem } from "./navigation";
import { accountWith, domainEntry, renderShell, stubResizeObserver } from "./test-support";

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

/** #94: arrow keys move focus between the group headers and links (no Tabster Mover in the nav). */

beforeAll(stubResizeObserver);
afterEach(() => {
  cleanup();
  // Reset the store first: setState on a persisted store writes through to localStorage.
  useNavGroupStore.setState({ choices: {} });
  localStorage.clear();
});

const NAV_ITEMS: readonly NavItem[] = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/page", label: "Some page", group: "Quality" },
  { to: "/other", label: "Other page", group: "Quality" },
  { to: "/plat", label: "Platform page", group: "Platform" },
];

/** Visible headers and links of the navigation, in DOM order. */
async function renderNav(): Promise<HTMLElement[]> {
  renderShell({
    account: accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]),
    respond: () =>
      new Response(JSON.stringify({ items: [domainEntry("commercial:t:s:domain:a", "A")] })),
    routes: {
      extraRoutes: [
        { path: "page", element: <p>page</p> },
        { path: "other", element: <p>other</p> },
        { path: "plat", element: <p>plat</p> },
      ],
      navItems: NAV_ITEMS,
    },
  });
  const nav = await screen.findByRole("navigation", { name: "Primary" });
  return Array.from(nav.querySelectorAll<HTMLElement>("a[href], button[data-nav-group]"));
}

function label(el: HTMLElement | undefined): string | null | undefined {
  return el?.textContent;
}

describe("navigation arrow keys", () => {
  it("walks headers and links in DOM order, skipping the links of a closed group", async () => {
    const stops = await renderNav();
    // Platform starts closed: its link is not in the DOM, only its header.
    expect(stops.map(label)).toEqual([
      "Overview",
      "Home",
      "Quality",
      "Some page",
      "Other page",
      "Platform",
    ]);
  });

  it("ArrowDown and ArrowUp move focus across headers and links and stop at the ends", async () => {
    const stops = await renderNav();
    const user = userEvent.setup();
    stops[0]?.focus();
    await user.keyboard("{ArrowDown}");
    expect(stops[1]).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(stops[2]).toHaveFocus();
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(stops[5]).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(stops[4]).toHaveFocus();
    await user.keyboard("{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}");
    expect(stops[0]).toHaveFocus();
  });

  it("Home and End jump to the first and last header or link", async () => {
    const stops = await renderNav();
    const user = userEvent.setup();
    stops[1]?.focus();
    await user.keyboard("{End}");
    expect(stops[5]).toHaveFocus();
    await user.keyboard("{Home}");
    expect(stops[0]).toHaveFocus();
  });

  it("moves from a link to the next header and back", async () => {
    const stops = await renderNav();
    const user = userEvent.setup();
    stops[1]?.focus();
    await user.keyboard("{ArrowDown}");
    expect(stops[2]).toHaveFocus();
    expect(stops[2]).toHaveAttribute("data-nav-group", "Quality");
    await user.keyboard("{ArrowUp}");
    expect(stops[1]).toHaveFocus();
  });

  it("includes a group's links once its header opens it", async () => {
    const stops = await renderNav();
    const user = userEvent.setup();
    const platform = stops[5];
    platform?.focus();
    await user.keyboard("{Enter}");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const link = within(nav).getByRole("link", { name: "Platform page" });
    await user.keyboard("{ArrowDown}");
    expect(link).toHaveFocus();
  });

  it("leaves every header and link in the tab order", async () => {
    const stops = await renderNav();
    for (const stop of stops) expect(stop).not.toHaveAttribute("tabindex", "-1");
  });
});
