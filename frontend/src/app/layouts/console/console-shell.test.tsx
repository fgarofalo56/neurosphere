import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactElement } from "react";
import { Outlet, type RouteObject } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { reloadStoredTheme, useThemeStore } from "../../../design-system";
import { useSandboxStore } from "../../../features/sandbox/store";
import { STRINGS as SANDBOX_STRINGS } from "../../../features/sandbox/strings";
import { useNavGroupStore } from "../../navGroupStore";
import { MAIN_ID } from "../shared/constants";
import { useShellModel } from "../shared/useShellModel";
import { stubResizeObserver } from "../../test-support";
import { HARNESS_NAV, HarnessLocation, renderLayoutApp } from "../layout-test-harness";
import { consoleLayoutModule } from "./index";

/**
 * Console shell (PRP-142 item 4): the shell contract, the icon rail (one named, tooltipped icon
 * per area with a visible entry), the page list of the current area only, roving arrow keys.
 */

beforeAll(stubResizeObserver);
beforeEach(() => {
  useSandboxStore.setState({ enabled: true });
  window.localStorage.clear();
  useNavGroupStore.setState({ choices: {} });
  reloadStoredTheme();
});
afterEach(() => {
  useSandboxStore.setState({ enabled: false });
  cleanup();
  window.localStorage.clear();
  reloadStoredTheme();
});

function ConsoleHost(): ReactElement {
  const model = useShellModel(HARNESS_NAV);
  const { Shell } = consoleLayoutModule;
  return (
    <Suspense fallback={null}>
      <Shell model={model} />
    </Suspense>
  );
}

function tree(): RouteObject[] {
  return [
    {
      path: "/",
      Component: ConsoleHost,
      children: [
        { index: true, element: <p data-testid="home-marker">home</p> },
        { path: "page", element: <HarnessLocation /> },
        { path: "*", element: <Outlet /> },
      ],
    },
  ];
}

function renderConsole(path = "/page") {
  return renderLayoutApp({ routeTree: tree(), path });
}

describe("Console shell contract", () => {
  it("is ready and renders one main, one Primary navigation, the skip link, banner and controls", async () => {
    expect(consoleLayoutModule.ready).toBe(true);
    act(() => {
      useThemeStore.getState().setSelectableLayouts(["classic", "console"]);
    });
    renderConsole();
    const mains = await screen.findAllByRole("main");
    expect(mains).toHaveLength(1);
    expect(mains[0]?.id).toBe(MAIN_ID);
    expect(within(mains[0] as HTMLElement).getByTestId("harness-location")).toBeTruthy();
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Skip to main content" })).toBeTruthy();
    expect(screen.getAllByRole("region", { name: SANDBOX_STRINGS.bannerName })).toHaveLength(1);
    expect(await screen.findByRole("combobox", { name: "Domain" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Account:/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Search pages Ctrl K" })).toBeTruthy();
  });

  it("renders the LIVE indicator in the header as classic does (when the style shows it)", async () => {
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    renderConsole();
    await screen.findAllByRole("main");
    const header = screen.getByRole("banner");
    expect(within(header).getByText("LIVE")).toBeTruthy();
  });
});

describe("Console rail and page list", () => {
  it("has one named icon per area that has a visible entry and none for a hidden one", async () => {
    renderConsole();
    const rail = await screen.findByRole("group", { name: "Areas" });
    const names = within(rail)
      .getAllByRole("button")
      .map((b) => b.getAttribute("aria-label"));
    // Admin holds only a permission-gated entry the viewer cannot see: no icon for it.
    expect(names).toEqual(["Overview", "Quality"]);
  });

  it("shows a tooltip with the area name on focus", async () => {
    const user = userEvent.setup();
    renderConsole();
    const quality = await railButton("Quality");
    await user.hover(quality);
    const tip = await screen.findByRole("tooltip");
    expect(tip.textContent).toBe("Quality");
  });

  it("lists only the pages of the current area and switches with the rail", async () => {
    const user = userEvent.setup();
    renderConsole("/page");
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Some page" })).toBeTruthy();
    expect(within(nav).queryByRole("link", { name: "Home" })).toBeNull();
    expect(within(nav).queryByRole("link", { name: "Secret page" })).toBeNull();

    await user.click(await railButton("Overview"));
    expect(await within(nav).findByRole("link", { name: "Home" })).toBeTruthy();
    expect(within(nav).queryByRole("link", { name: "Some page" })).toBeNull();
    expect((await railButton("Overview")).getAttribute("aria-pressed")).toBe("true");
  });

  it("moves between rail icons with the arrow keys and keeps one tab stop", async () => {
    const user = userEvent.setup();
    renderConsole("/page");
    const overview = await railButton("Overview");
    const quality = await railButton("Quality");
    // The current area is the tab stop; the other icon is reachable by arrow keys.
    expect(quality.getAttribute("tabindex")).toBe("0");
    expect(overview.getAttribute("tabindex")).toBe("-1");
    act(() => quality.focus());
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(overview);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(quality);
  });

  it("writes no nav-group state when the rail picks the current or an already open group", async () => {
    const user = userEvent.setup();
    renderConsole("/page");
    // Quality is the current group; Overview is open by default: neither click may persist.
    await user.click(await railButton("Quality"));
    await user.click(await railButton("Overview"));
    expect(useNavGroupStore.getState().choices).toEqual({});
  });

  it("opens a closed group when the rail picks it", async () => {
    const user = userEvent.setup();
    renderConsole("/page");
    useNavGroupStore.getState().setOpen("Overview", false);
    await user.click(await railButton("Overview"));
    expect(useNavGroupStore.getState().choices["Overview"]).toBe(true);
  });

  it("keeps the page list on the current area when the route changes", async () => {
    renderConsole("/");
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    await waitFor(() => expect(within(nav).getByRole("link", { name: "Home" })).toBeTruthy());
    expect(within(nav).queryByRole("link", { name: "Some page" })).toBeNull();
  });
});

async function railButton(name: string): Promise<HTMLElement> {
  const rail = await screen.findByRole("group", { name: "Areas" });
  return within(rail).getByRole("button", { name });
}
