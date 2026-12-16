import { act, cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import {
  THEME_NAMES,
  THEME_PACKS,
  UI_STYLE_IDS,
  getUiStyle,
  reloadStoredTheme,
  resolveStyledTheme,
  useThemeStore,
} from "../../../design-system";
import { TEXT_MIN, contrastRatio } from "../../../design-system/themes";
import { stubResizeObserver } from "../../test-support";
import { MAIN_ID } from "../shared/constants";
import { renderLayoutApp } from "../layout-test-harness";
import {
  BRIEFING_NAV,
  adminDomain,
  briefingTree,
  stubMatchMedia,
  viewerDomain,
} from "./briefing-test-support";
import { briefingLayoutModule } from "./index";
import { CURRENT_ITEM_TOKENS, resolveTopItems } from "./topItems";

// Full provider stack: a loaded machine exceeds the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

beforeAll(stubResizeObserver);
beforeEach(() => {
  window.localStorage.clear();
  reloadStoredTheme();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  useThemeStore.getState().setSelectableLayouts(["classic"]);
  reloadStoredTheme();
});

function primaryNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Primary" });
}

describe("briefing module", () => {
  it("is ready and has a shell and a home", () => {
    expect(briefingLayoutModule.ready).toBe(true);
    expect(briefingLayoutModule.Shell).toBeTypeOf("function");
    expect(briefingLayoutModule.Home).toBeTypeOf("function");
  });
});

describe("resolveTopItems", () => {
  it("resolves the four targets from the model and carries the domain", () => {
    const items = resolveTopItems(BRIEFING_NAV, "d:1");
    expect(items.map((i) => [i.label, i.to])).toEqual([
      ["Briefing", "/"],
      ["Estate map", "/map"],
      ["Agents and policies", "/catalog"],
      ["Sources", "/admin/sources/connectors"],
    ]);
    expect(items[1]?.href).toBe("/map?domain_id=d%3A1");
    expect(resolveTopItems(BRIEFING_NAV, "")[1]?.href).toBe("/map");
  });

  it("drops an item whose target entry is not in the model", () => {
    const without = BRIEFING_NAV.filter((i) => i.to !== "/admin/sources/connectors");
    expect(resolveTopItems(without, "").map((i) => i.label)).toEqual([
      "Briefing",
      "Estate map",
      "Agents and policies",
    ]);
  });

  it("falls back to the policies entry when the catalog entry is hidden", () => {
    const items = resolveTopItems(
      [
        { to: "/", label: "Home" },
        { to: "/governance/policies", label: "Policies" },
      ],
      "",
    );
    expect(items.map((i) => [i.label, i.to])).toEqual([
      ["Briefing", "/"],
      ["Agents and policies", "/governance/policies"],
    ]);
  });

  it("offers nothing the model did not list", () => {
    expect(resolveTopItems([], "")).toEqual([]);
  });
});

describe("current top item colours", () => {
  const { foreground, background, backgroundHover } = CURRENT_ITEM_TOKENS;

  it("pins the neutral pair (brand foreground on brand background 2 failed 4.5:1 in light)", () => {
    expect(foreground).toBe("colorNeutralForeground1");
    expect(background).toBe("colorNeutralBackground3");
    expect(backgroundHover).toBe("colorNeutralBackground3Hover");
  });

  for (const pack of Object.values(THEME_PACKS)) {
    for (const styleId of UI_STYLE_IDS) {
      for (const mode of THEME_NAMES) {
        it(`${pack.id} / ${styleId} / ${mode}: text on the current item is at least 4.5:1`, () => {
          const theme = resolveStyledTheme(pack, mode, getUiStyle(styleId));
          for (const bg of [background, backgroundHover]) {
            expect(
              contrastRatio(String(theme[foreground]), String(theme[bg])),
            ).toBeGreaterThanOrEqual(TEXT_MIN);
          }
        });
      }
    }
  }
});

describe("Briefing shell", () => {
  it("renders the LIVE indicator in the header as classic does (when the style shows it)", async () => {
    act(() => {
      useThemeStore.getState().setStyle("ops-console");
    });
    renderLayoutApp({ routeTree: briefingTree(), domains: [adminDomain()], path: "/page" });
    await screen.findAllByRole("main");
    expect(within(screen.getByRole("banner")).getByText("LIVE")).toBeTruthy();
  });

  it("renders one main, one Primary navigation with exactly five items, the skip link and the header controls", async () => {
    renderLayoutApp({ routeTree: briefingTree(), domains: [adminDomain()], path: "/page" });
    const mains = await screen.findAllByRole("main");
    expect(mains).toHaveLength(1);
    expect(mains[0]?.id).toBe(MAIN_ID);
    expect(within(mains[0] as HTMLElement).getByTestId("harness-location")).toBeTruthy();
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Skip to main content" })).toBeTruthy();
    expect(await screen.findByRole("combobox", { name: "Domain" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Account:/ })).toBeTruthy();

    const nav = within(primaryNav());
    await nav.findByRole("link", { name: "Sources" });
    const links = nav.getAllByRole("link").map((a) => a.textContent);
    expect(links).toEqual(["Briefing", "Estate map", "Agents and policies", "Sources"]);
    expect(nav.getByRole("button", { name: "All pages" })).toBeTruthy();
    expect(nav.getAllByRole("link").length + nav.getAllByRole("button").length).toBe(5);
    expect(nav.getByRole("link", { name: "Estate map" }).getAttribute("href")).toBe(
      "/map?domain_id=d%3A1",
    );
  });

  it("hides a top item whose entry the model does not list", async () => {
    renderLayoutApp({ routeTree: briefingTree(), domains: [viewerDomain()], path: "/page" });
    const nav = within(await screen.findByRole("navigation", { name: "Primary" }));
    await nav.findByRole("link", { name: "Estate map" });
    expect(nav.queryByRole("link", { name: "Sources" })).toBeNull();
    expect(nav.getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Briefing",
      "Estate map",
      "Agents and policies",
    ]);
  });

  it("marks the current item with aria-current and moves with the arrow keys", async () => {
    const user = userEvent.setup();
    renderLayoutApp({ routeTree: briefingTree(), domains: [adminDomain()], path: "/map" });
    const nav = within(await screen.findByRole("navigation", { name: "Primary" }));
    const map = await nav.findByRole("link", { name: "Estate map" });
    expect(map.getAttribute("aria-current")).toBe("page");
    expect(nav.getByRole("link", { name: "Briefing" }).getAttribute("aria-current")).toBeNull();
    await nav.findByRole("link", { name: "Sources" });
    act(() => {
      nav.getByRole("link", { name: "Briefing" }).focus();
    });
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(map);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(nav.getByRole("button", { name: "All pages" }));
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(nav.getByRole("link", { name: "Briefing" }));
  });

  it("has ten focusable elements before main: skip link, five top items (the shell adds these), domain picker and its clear button, sandbox switch, account menu", async () => {
    renderLayoutApp({ routeTree: briefingTree(), domains: [adminDomain()], path: "/page" });
    const main = (await screen.findAllByRole("main"))[0] as HTMLElement;
    await within(primaryNav()).findByRole("link", { name: "Sources" });
    await screen.findByRole("combobox", { name: "Domain" });
    const focusable = Array.from(
      document.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select, [role="combobox"], [tabindex]:not([tabindex="-1"])',
      ),
    ).filter(
      (el) =>
        !el.hasAttribute("data-tabster-dummy") &&
        Boolean(main.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING),
    );
    expect(focusable).toHaveLength(10);
  });

  it("uses the layout's serif display stack for the brand", async () => {
    act(() => {
      useThemeStore.getState().setSelectableLayouts(["classic", "briefing"]);
      useThemeStore.getState().setLayout("briefing");
    });
    renderLayoutApp({ routeTree: briefingTree(), domains: [viewerDomain()], path: "/page" });
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    const brand = nav.parentElement?.firstElementChild as HTMLElement;
    expect(brand.style.fontFamily).toContain("Georgia");
  });

  it("folds the items into one Menu button under 720 px", async () => {
    stubMatchMedia(["(max-width: 720px)"]);
    renderLayoutApp({ routeTree: briefingTree(), domains: [adminDomain()], path: "/page" });
    const nav = within(await screen.findByRole("navigation", { name: "Primary" }));
    expect(nav.queryAllByRole("link")).toHaveLength(0);
    expect(nav.getAllByRole("button")).toHaveLength(1);
    const menu = nav.getByRole("button", { name: "Menu" });
    await userEvent.setup().click(menu);
    const sheet = await screen.findByRole("dialog", { name: "Menu" });
    const top = within(within(sheet).getByTestId("briefing-sheet-top-items"));
    expect(top.getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Briefing",
      "Estate map",
      "Agents and policies",
      "Sources",
    ]);
  });
});
