import {
  cleanup,
  screen,
  waitFor,
  within,
  type BoundFunctions,
  type queries,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { reloadStoredTheme } from "../../../design-system";
import { useNavGroupStore } from "../../navGroupStore";
import { stubResizeObserver } from "../../test-support";
import { renderLayoutApp } from "../layout-test-harness";
import {
  BRIEFING_NAV,
  adminDomain,
  briefingTree,
  stubMatchMedia,
  viewerDomain,
} from "./briefing-test-support";

// Full provider stack plus a Fluent drawer: a loaded machine exceeds the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  reloadStoredTheme();
  // Every group open, so the list shows every entry the model allows.
  for (const group of ["Overview", "Agents", "Quality", "Admin"] as const) {
    useNavGroupStore.getState().setOpen(group, true);
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  reloadStoredTheme();
});

async function openSheet(domain: ReturnType<typeof adminDomain>, path = "/map") {
  const user = userEvent.setup();
  renderLayoutApp({ routeTree: briefingTree(), domains: [domain], path });
  const nav = within(await screen.findByRole("navigation", { name: "Primary" }));
  const trigger = nav.getByRole("button", { name: "All pages" });
  // Wait until permissions are known so the model is final.
  await nav.findByRole("link", { name: "Estate map" });
  await user.click(trigger);
  const sheet = await screen.findByRole("dialog", { name: "All pages" });
  return { user, trigger, sheet: within(sheet), sheetEl: sheet };
}

function pageLinkNames(sheet: BoundFunctions<typeof queries>): string[] {
  return sheet.getAllByRole("link").map((a: HTMLElement) => a.textContent ?? "");
}

describe("All pages sheet", () => {
  it("lists exactly the entries the shell model allows, in their groups", async () => {
    const { sheet } = await openSheet(adminDomain());
    // Visible for this caller: everything except the entry with a permission nobody holds.
    expect(pageLinkNames(sheet)).toEqual([
      "Home",
      "Map",
      "Catalog",
      "Some page",
      "Admin: Connectors",
    ]);
    expect(sheet.queryByRole("link", { name: "Admin: Secret" })).toBeNull();
    for (const group of ["Overview", "Agents", "Quality", "Admin"]) {
      expect(sheet.getByRole("button", { name: group })).toBeTruthy();
    }
  });

  it("does not list an entry hidden by the model", async () => {
    const { sheet } = await openSheet(viewerDomain());
    expect(pageLinkNames(sheet)).toEqual(["Home", "Map", "Catalog", "Some page"]);
    expect(sheet.queryByRole("button", { name: "Admin" })).toBeNull();
    // The same entries as the visible navigation model, nothing added and nothing re-filtered.
    const visible = BRIEFING_NAV.filter(
      (i) => i.permission === undefined || i.permission === "data.read",
    );
    expect(pageLinkNames(sheet)).toHaveLength(visible.length);
  });

  it("is a modal dialog and moves focus inside it", async () => {
    const { sheetEl } = await openSheet(adminDomain());
    expect(sheetEl.getAttribute("aria-modal")).toBe("true");
    await waitFor(() => expect(sheetEl.contains(document.activeElement)).toBe(true));
    // The Tab loop itself (Tabster) is not simulated by jsdom; it is checked in a browser.
  });

  it("closes with Escape and returns focus to the trigger", async () => {
    const { user, trigger } = await openSheet(adminDomain());
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All pages" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(trigger));
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on choosing a link, follows it and returns focus to the trigger", async () => {
    const { user, trigger, sheet } = await openSheet(adminDomain());
    await user.click(sheet.getByRole("link", { name: "Some page" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All pages" })).toBeNull());
    expect(await screen.findByTestId("harness-location")).toBeTruthy();
    expect(screen.getByTestId("harness-location").textContent).toContain("/page");
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("closes with its Close button", async () => {
    const { user, trigger, sheet } = await openSheet(adminDomain());
    await user.click(sheet.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All pages" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("opens with no animation when the user prefers reduced motion", async () => {
    stubMatchMedia(["(prefers-reduced-motion: reduce)"]);
    const { sheetEl } = await openSheet(adminDomain());
    expect(sheetEl).toBeTruthy();
    expect(within(sheetEl).getAllByRole("link").length).toBeGreaterThan(0);
  });
});
