import { act, cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactElement } from "react";
import { Outlet, type RouteObject } from "react-router";
import { afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { reloadStoredTheme } from "../../../design-system";
import { stubResizeObserver } from "../../test-support";
import { HARNESS_NAV, HarnessLocation, renderLayoutApp } from "../layout-test-harness";
import { useShellModel } from "../shared/useShellModel";
import { isPaletteShortcut } from "./ConsolePalette";
import { consoleLayoutModule } from "./index";

/**
 * Console palette (PRP-142 item 4): the header field and Ctrl K open the shared page palette; it
 * lists only visible pages, Enter opens the page, Escape closes it and returns focus.
 */

/** The trigger's accessible name is its visible text: the label then the keycap. */
const TRIGGER_NAME = "Search pages Ctrl K";

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  reloadStoredTheme();
});
afterEach(() => {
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

const TREE: RouteObject[] = [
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

async function openFromField(user: ReturnType<typeof userEvent.setup>): Promise<HTMLElement> {
  const field = await screen.findByRole("button", { name: TRIGGER_NAME });
  await user.click(field);
  return field;
}

describe("isPaletteShortcut", () => {
  it("accepts Ctrl K and Cmd K only", () => {
    expect(isPaletteShortcut(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }))).toBe(true);
    expect(isPaletteShortcut(new KeyboardEvent("keydown", { key: "K", metaKey: true }))).toBe(true);
    expect(isPaletteShortcut(new KeyboardEvent("keydown", { key: "k" }))).toBe(false);
    expect(
      isPaletteShortcut(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, shiftKey: true })),
    ).toBe(false);
  });
});

describe("Console palette", () => {
  it("opens from the field and lists only visible pages", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    await openFromField(user);
    const list = await screen.findByRole("listbox", { name: "Pages" });
    const labels = Array.from(list.querySelectorAll("[role=option]")).map(
      (o) => o.firstElementChild?.textContent,
    );
    expect(labels).toEqual(["Home", "Some page"]);
    // A permission-gated page is not offered, even when searched for by name.
    await user.type(screen.getByRole("combobox", { name: "Page name" }), "Secret");
    expect(await screen.findByText("No page matches.")).toBeTruthy();
  });

  it("opens with Ctrl K from anywhere", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    await screen.findByRole("button", { name: TRIGGER_NAME });
    await user.keyboard("{Control>}k{/Control}");
    expect(await screen.findByRole("combobox", { name: "Page name" })).toBeTruthy();
  });

  it("names the trigger with its visible label (axe label-content-name-mismatch)", async () => {
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    const field = await screen.findByRole("button", { name: TRIGGER_NAME });
    expect(field.hasAttribute("aria-label")).toBe(false);
    const visible = field.textContent ?? "";
    expect(visible).toContain("Search pages");
    // The accessible name (computed by Testing Library) contains the whole visible text.
    expect(TRIGGER_NAME.replace(/\s+/g, "")).toContain(visible.replace(/\s+/g, ""));
  });

  it("returns focus to the trigger when Ctrl K was pressed with nothing focused", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    const field = await screen.findByRole("button", { name: TRIGGER_NAME });
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    expect(document.activeElement).toBe(document.body);
    await user.keyboard("{Control>}k{/Control}");
    await screen.findByRole("combobox", { name: "Page name" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Page name" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(field));
  });

  it("finds a page by name and opens it with Enter", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    await openFromField(user);
    await user.type(await screen.findByRole("combobox", { name: "Page name" }), "hom{Enter}");
    expect(await screen.findByTestId("home-marker")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Page name" })).toBeNull());
  });

  it("closes on Escape and returns focus to the field", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: TREE, path: "/page" });
    const field = await openFromField(user);
    await screen.findByRole("combobox", { name: "Page name" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Page name" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(field));
  });
});
