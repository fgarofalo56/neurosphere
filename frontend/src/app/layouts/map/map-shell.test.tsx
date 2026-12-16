import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { Outlet, type RouteObject } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { STRINGS as SANDBOX_STRINGS } from "../../../features/sandbox/strings";
import { useSandboxStore } from "../../../features/sandbox/store";
import { MAIN_ID } from "../shared/constants";
import { useShellModel } from "../shared/useShellModel";
import {
  HARNESS_NAV,
  HarnessLocation,
  harnessDomain,
  renderLayoutApp,
} from "../layout-test-harness";
import { stubResizeObserver } from "../../test-support";
import { MapShell } from "./MapShell";

// Fluent dialogs and drawers are slow to mount in jsdom; a loaded run can exceed the 5 s default.
vi.setConfig({ testTimeout: 30_000 });
// The shell never imports the renderer; the mock keeps the rule explicit if that ever changes.
vi.mock("../../../features/map/renderer", () => ({ createMapRenderer: vi.fn() }));

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  useSandboxStore.setState({ enabled: true });
});
afterEach(() => {
  cleanup();
  useSandboxStore.setState({ enabled: false });
  window.localStorage.clear();
});

function tree(): RouteObject[] {
  function Host(): ReactElement {
    const model = useShellModel(HARNESS_NAV);
    return <MapShell model={model} />;
  }
  return [
    {
      path: "/",
      Component: Host,
      children: [
        { path: "page", element: <HarnessLocation /> },
        { path: "*", element: <Outlet /> },
      ],
    },
  ];
}

function renderShell() {
  return renderLayoutApp({ routeTree: tree(), domains: [harnessDomain("d:1", "One")] });
}

describe("MapShell honours the shell contract", () => {
  it("renders one main with the page, one Primary navigation, the skip link, banner and header controls", async () => {
    renderShell();
    const mains = await screen.findAllByRole("main");
    expect(mains).toHaveLength(1);
    expect(mains[0]?.id).toBe(MAIN_ID);
    expect(mains[0]?.getAttribute("tabindex")).toBe("-1");
    expect(within(mains[0] as HTMLElement).getByTestId("harness-location")).toBeTruthy();
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Skip to main content" })).toBeTruthy();
    expect(screen.getAllByRole("region", { name: SANDBOX_STRINGS.bannerName })).toHaveLength(1);
    expect(await screen.findByRole("combobox", { name: "Domain" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Account:/ })).toBeTruthy();
    act(() => {
      screen.getByRole("link", { name: "Skip to main content" }).click();
    });
    expect(document.activeElement?.id).toBe(MAIN_ID);
  });

  it("hosts exactly one copilot dock inside the assistant panel", async () => {
    renderShell();
    const assistant = await screen.findByRole("complementary", { name: "Assistant" });
    expect(screen.getAllByTestId("copilot-toggle")).toHaveLength(1);
    expect(within(assistant).getByTestId("copilot-toggle")).toBeTruthy();
    const user = userEvent.setup();
    await user.click(within(assistant).getByTestId("copilot-toggle"));
    // The dock's panel (and with it its not-configured state) opens inside the side column.
    expect(within(assistant).getByTestId("copilot-panel")).toBeTruthy();
  });

  it("does not render the map renderer, canvas or layer toggles outside the home", async () => {
    renderShell();
    await screen.findByRole("main");
    expect(screen.queryByTestId("estate-map")).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "Map layers" })).toBeNull();
  });
});

describe("Browse all pages", () => {
  it("opens the grouped list, closes on Escape and returns focus to its button", async () => {
    renderShell();
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Browse all pages" });
    await user.click(button);
    const dialog = await screen.findByRole("dialog", { name: "All pages", hidden: true });
    // Exactly the model's visible entries: the permission-gated page is not listed.
    expect(
      await within(dialog).findByRole("link", { name: "Some page", hidden: true }),
    ).toBeTruthy();
    expect(within(dialog).queryByRole("link", { name: "Secret page", hidden: true })).toBeNull();
    // Still one Primary landmark: the drawer is a dialog.
    expect(screen.getAllByRole("navigation", { name: "Primary", hidden: true })).toHaveLength(1);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All pages" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(button));
  });

  it("closes after a page link is followed", async () => {
    renderShell();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Browse all pages" }));
    const dialog = await screen.findByRole("dialog", { name: "All pages", hidden: true });
    await user.click(await within(dialog).findByRole("link", { name: "Some page", hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All pages" })).toBeNull());
  });
});

describe("page search", () => {
  it("opens the page palette from the field and from Ctrl K, and Enter opens the page", async () => {
    renderShell();
    const user = userEvent.setup();
    const field = await screen.findByRole("textbox", { name: "Search pages" });
    await user.click(field);
    const palette = await screen.findByRole("dialog", { name: "Go to page", hidden: true });
    expect(palette).toBeTruthy();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Go to page" })).toBeNull());
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    const combo = await screen.findByRole("combobox", { name: "Page name", hidden: true });
    await user.type(combo, "some");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Go to page" })).toBeNull());
  });

  it("lists only visible pages in the palette", async () => {
    renderShell();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("textbox", { name: "Search pages" }));
    const combo = await screen.findByRole("combobox", { name: "Page name", hidden: true });
    await user.type(combo, "secret");
    expect(await screen.findByText("No page matches.")).toBeTruthy();
  });
});
