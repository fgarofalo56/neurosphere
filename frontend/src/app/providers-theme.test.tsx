import type { IPublicClientApplication } from "@azure/msal-browser";
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { createStubMsalInstance } from "../../tests/e2e-support/stubMsal";
import { THEME_STORAGE_KEY, getUiLayout, reloadStoredTheme, useThemeStore } from "../design-system";
import { LAYOUT_MODULES, selectableLayoutIds } from "./layouts/registry";
import { ConfigContext } from "./ConfigContext";
import { Providers } from "./Providers";
import { createMsalAuthClient } from "../auth";
import type { AppConfig } from "./config";

/**
 * #125: the deployment default theme must reach screens that render before the shell, such as
 * the sign-in redirect screen. Providers is rendered here WITHOUT Shell and with no signed-in
 * account, so only the auth fallback is on screen.
 */

const CONFIG: AppConfig = {
  cloud: "commercial",
  tenantId: "t",
  clientId: "c",
  apiBaseUrl: "http://api.test",
  apiScope: "api://test/access",
  defaultThemePack: "sample-agency",
  defaultThemeMode: "dark",
};

/** MSAL with no account: the AuthGate shows its fallback and calls loginRedirect. */
function signedOut(): IPublicClientApplication {
  const base = createStubMsalInstance() as unknown as Record<string, unknown>;
  return {
    ...base,
    getAllAccounts: () => [],
    getActiveAccount: () => null,
  } as unknown as IPublicClientApplication;
}

function renderRedirectScreen(config: AppConfig): HTMLElement {
  const { container } = render(
    <ConfigContext.Provider value={config}>
      <Providers authClient={createMsalAuthClient(config, signedOut())}>
        <p>app</p>
      </Providers>
    </ConfigContext.Provider>,
  );
  const root = container.querySelector<HTMLElement>("[data-theme]");
  if (root === null) throw new Error("theme root not rendered");
  return root;
}

beforeEach(() => {
  window.localStorage.clear();
  reloadStoredTheme();
});
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  reloadStoredTheme();
});

describe("deployment default theme before the shell", () => {
  it("applies the configured pack and mode to the sign-in redirect screen", () => {
    const root = renderRedirectScreen(CONFIG);
    expect(root.dataset["theme"]).toBe("dark");
    expect(root.dataset["themePack"]).toBe("sample-agency");
    expect(root.textContent).not.toContain("app");
  });

  it("keeps a saved user choice over the deployment default", () => {
    window.localStorage.setItem(
      THEME_STORAGE_KEY,
      JSON.stringify({ packId: "default", themeName: "light" }),
    );
    reloadStoredTheme();
    const root = renderRedirectScreen(CONFIG);
    expect(root.dataset["theme"]).toBe("light");
    expect(root.dataset["themePack"]).toBe("default");
  });

  it("applies a deployment default layout with its own style and preferred mode (PRP-142)", () => {
    for (const defaultLayout of ["console", "briefing", "map"] as const) {
      const root = renderRedirectScreen({ ...CONFIG, defaultThemeMode: undefined, defaultLayout });
      const layout = getUiLayout(defaultLayout);
      expect(LAYOUT_MODULES[defaultLayout].ready).toBe(true);
      expect(root.dataset["uiLayout"]).toBe(defaultLayout);
      expect(root.dataset["uiStyle"]).toBe(layout.styleId);
      expect(root.dataset["theme"]).toBe(layout.preferredMode);
      cleanup();
      reloadStoredTheme();
    }
    expect(useThemeStore.getState().selectableLayoutIds).toEqual(selectableLayoutIds());
  });

  it("falls back to Briefing with no default, and for a default that names the removed classic", () => {
    const none = renderRedirectScreen({ ...CONFIG, defaultThemeMode: undefined });
    expect(none.dataset["uiLayout"]).toBe("briefing");
    expect(none.dataset["theme"]).toBe("light");
    cleanup();
    reloadStoredTheme();
    const retired = renderRedirectScreen({
      ...CONFIG,
      defaultThemeMode: undefined,
      defaultLayout: "classic" as never,
    });
    expect(retired.dataset["uiLayout"]).toBe("briefing");
  });
});
