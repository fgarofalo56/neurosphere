import { EventType, type AccountInfo, type IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { useQuery } from "@tanstack/react-query";
import { createApiClient, ForbiddenError, QueryProvider } from "../api/index.js";
import { createStubMsalInstance } from "../../tests/e2e-support/stubMsal";
import { createMsalAuthClient } from "../auth/msal";
import { registerAuthClient } from "../auth/token";
import { OidcAccountContext } from "../auth/useAccount";
import { humanizeId } from "../design-system";
import {
  DomainProvider,
  LAST_DOMAIN_KEY_PREFIX,
  NO_DOMAINS_MESSAGE,
  domainLabel,
  domainSecondaryText,
  lastDomainStorageKey,
  pseudonymousUserKey,
  useDomainData,
} from "./domain";
import {
  accountWith,
  domainEntry,
  problemResponse,
  renderShell,
  stubResizeObserver,
} from "./test-support";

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

const FINANCE = "commercial:t:sandbox:domain:finance";
const OPS = "commercial:t:sandbox:domain:ops";
const NAMELESS = "commercial:t:sandbox:domain:nameless";

const LIST = [
  domainEntry(FINANCE, "Finance"),
  domainEntry(NAMELESS, "Nameless", "derived"),
  domainEntry(OPS, "Operations"),
];

function ok(items = LIST): () => Response {
  return () => new Response(JSON.stringify({ items }), { status: 200 });
}

beforeAll(stubResizeObserver);
beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

function newAccount() {
  return accountWith(`home-${crypto.randomUUID()}`, ["Viewer"]);
}

/** Options are named by the readable name followed by the id (secondary text, PRP-142). */
async function chooseDomain(name: string): Promise<void> {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("combobox", { name: "Domain" }));
  const options = await screen.findAllByRole("option");
  const match = options.find((o) => o.textContent?.startsWith(name) === true);
  if (match === undefined) throw new Error(`no domain option named ${name}`);
  await user.click(match);
}

describe("domain switcher", () => {
  it("lists readable names first and each id as secondary text, never name unavailable", async () => {
    renderShell({ account: newAccount(), respond: ok() });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("combobox", { name: "Domain" }));
    const options = await screen.findAllByRole("option");
    // The derived name comes from the last id segment, never the bare id or "name unavailable".
    const primary = options.map((o) => o.querySelector("span > span")?.textContent);
    expect(primary).toEqual(["Finance", "Nameless", "Operations"]);
    const secondary = options.map((o) => o.querySelector("[data-slot='entity-id']")?.textContent);
    expect(secondary).toEqual([FINANCE, NAMELESS, OPS]);
    for (const option of options) expect(option.textContent).not.toContain("name unavailable");
  });

  it("derives a readable name when the catalog name is blank or the URL domain is unlisted", async () => {
    const blank = domainEntry(`${OPS}-eu-west`, "  ");
    renderShell({
      account: newAccount(),
      respond: ok([blank, domainEntry(FINANCE, "Finance")]),
      path: `/page?domain_id=${encodeURIComponent(`${OPS}-eu-west`)}`,
    });
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Ops eu west"));
    expect(box.textContent).not.toContain(OPS);
    cleanup();
    renderShell({
      account: newAccount(),
      respond: ok(),
      path: `/page?domain_id=${encodeURIComponent("commercial:t:sandbox:domain:unlisted-one")}`,
    });
    const other = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(other).toHaveTextContent("Unlisted one"));
    expect(other.textContent).not.toContain("commercial:");
  });

  it("selecting a domain sets ?domain_id= and every nav link carries it", async () => {
    const { router } = renderShell({ account: newAccount(), respond: ok() });
    await chooseDomain("Operations");
    await waitFor(() =>
      expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(OPS)}`),
    );
    expect(router.state.location.pathname).toBe("/page");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const hrefs = within(nav)
      .getAllByRole("link")
      .map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual([
      `/?domain_id=${encodeURIComponent(OPS)}`,
      `/page?domain_id=${encodeURIComponent(OPS)}`,
    ]);
  });

  it("shows the first readable domain when nothing is in the URL or storage", async () => {
    renderShell({ account: newAccount(), respond: ok() });
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Finance"));
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Some page" }).getAttribute("href")).toBe(
      `/page?domain_id=${encodeURIComponent(FINANCE)}`,
    );
  });

  it("keeps a domain from the URL as the source of truth", async () => {
    renderShell({
      account: newAccount(),
      respond: ok(),
      path: `/page?domain_id=${encodeURIComponent(OPS)}`,
    });
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Operations"));
  });

  it("shows No domains are assigned to you on 403", async () => {
    renderShell({ account: newAccount(), respond: () => problemResponse(403) });
    expect(await screen.findByText(NO_DOMAINS_MESSAGE)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Domain" })).toBeNull();
  });

  it("says the list could not be loaded on other failures, without claiming no domains", async () => {
    renderShell({ account: newAccount(), respond: () => problemResponse(500) });
    expect(await screen.findByText("Domains could not be loaded")).toBeInTheDocument();
    expect(screen.queryByText(NO_DOMAINS_MESSAGE)).toBeNull();
  });
});

/** A page whose one read is refused, like a domain-scoped page on a domain the caller lacks. */
function RefusedRead() {
  useQuery({
    queryKey: ["test", "refused-read"],
    queryFn: () =>
      Promise.reject(
        new ForbiddenError({ status: 403, retryable: false, correlationId: "corr-test" }),
      ),
    retry: false,
  });
  return <p>page body</p>;
}

describe("a URL domain the API refuses", () => {
  const gone = "commercial:t:sandbox:domain:gone";
  const routes = { extraRoutes: [{ path: "refused", element: <RefusedRead /> }] };

  it("says so in the header and switches to a readable domain on request", async () => {
    const { router } = renderShell({
      account: newAccount(),
      respond: ok(),
      path: `/refused?domain_id=${encodeURIComponent(gone)}`,
      routes,
    });
    const note = await screen.findByTestId("domain-refused-note");
    expect(note).toHaveTextContent("You do not have access to Gone.");
    expect(note.textContent).not.toContain("commercial:");
    // The URL is still the source of truth until the caller chooses.
    expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(gone)}`);
    await userEvent.setup().click(within(note).getByRole("button", { name: "Switch to Finance" }));
    await waitFor(() =>
      expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(FINANCE)}`),
    );
    expect(screen.queryByTestId("domain-refused-note")).toBeNull();
  });

  it("stays silent for an unlisted domain nothing has refused, and for a listed one", async () => {
    renderShell({
      account: newAccount(),
      respond: ok(),
      path: `/page?domain_id=${encodeURIComponent(gone)}`,
    });
    await screen.findByRole("combobox", { name: "Domain" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByTestId("domain-refused-note")).toBeNull();
    cleanup();
    renderShell({
      account: newAccount(),
      respond: ok(),
      path: `/refused?domain_id=${encodeURIComponent(OPS)}`,
      routes,
    });
    await screen.findByText("page body");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByTestId("domain-refused-note")).toBeNull();
  });
});

describe("empty domain list", () => {
  it("shows the no-domains message for a 200 with no items and invents no domain", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const { router } = renderShell({ account: newAccount(), respond: ok([]) });
    expect(await screen.findByText(NO_DOMAINS_MESSAGE)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Domain" })).toBeNull();
    expect(router.state.location.search).toBe("");
    expect(setItem).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
  });
});

describe("default domain in the URL", () => {
  it("replaces a missing domain_id with the default, keeping other params and the hash", async () => {
    const { router } = renderShell({
      account: newAccount(),
      respond: ok(),
      path: "/page?x=1#frag",
    });
    await waitFor(() => expect(router.state.location.search).toContain("domain_id="));
    const params = new URLSearchParams(router.state.location.search);
    expect(params.get("domain_id")).toBe(FINANCE);
    expect(params.get("x")).toBe("1");
    expect(router.state.location.hash).toBe("#frag");
    // A replace, not a push: the history action is REPLACE and the entry count did not grow.
    expect(router.state.historyAction).toBe("REPLACE");
    expect(localStorage.length).toBe(0);
  });

  it("uses the remembered domain as the default", async () => {
    const account = newAccount();
    const userKey = await pseudonymousUserKey(account.homeAccountId);
    localStorage.setItem(lastDomainStorageKey(userKey ?? ""), OPS);
    const { router } = renderShell({ account, respond: ok() });
    await waitFor(() =>
      expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(OPS)}`),
    );
  });

  it("never touches a domain_id that is present, readable or not", async () => {
    const gone = "commercial:t:sandbox:domain:gone";
    for (const id of [OPS, gone]) {
      const path = `/page?domain_id=${encodeURIComponent(id)}`;
      const { router } = renderShell({ account: newAccount(), respond: ok(), path });
      await screen.findByRole("combobox", { name: "Domain" });
      expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(id)}`);
      expect(router.state.historyAction).toBe("POP");
      cleanup();
    }
  });

  it("rewrites exactly once and does not loop", async () => {
    const { router } = renderShell({ account: newAccount(), respond: ok() });
    const navigate = vi.spyOn(router, "navigate");
    await waitFor(() => expect(router.state.location.search).toContain("domain_id="));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(router.state.location.search).toBe(`?domain_id=${encodeURIComponent(FINANCE)}`);
  });

  it("does not rewrite when the list could not be loaded", async () => {
    const { router } = renderShell({ account: newAccount(), respond: () => problemResponse(403) });
    await screen.findByText(NO_DOMAINS_MESSAGE);
    expect(router.state.location.search).toBe("");
  });
});

describe("last selected domain in localStorage", () => {
  it("stores the domain id only, under a pseudonymous key, and nothing else", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const account = newAccount();
    renderShell({ account, respond: ok() });
    await chooseDomain("Operations");

    const userKey = await pseudonymousUserKey(account.homeAccountId);
    expect(userKey).toMatch(/^[0-9a-f]{32}$/);
    const key = lastDomainStorageKey(userKey ?? "");
    await waitFor(() => expect(setItem).toHaveBeenCalledWith(key, OPS));

    // Every write to localStorage is that one key with that one value.
    expect(setItem.mock.calls).toEqual([[key, OPS]]);
    expect(localStorage.length).toBe(1);
    expect(localStorage.key(0)).toBe(key);
    // The raw account id and e-mail never appear in storage.
    const dump = JSON.stringify({ ...localStorage });
    expect(dump).not.toContain(account.homeAccountId);
    expect(dump).not.toContain(account.username);
    expect(key.startsWith(LAST_DOMAIN_KEY_PREFIX)).toBe(true);
  });

  it("remembers the domain of an OIDC account, which MSAL does not know (issue 742)", async () => {
    const id = "https://idp.example.test/realms/ns|subject-1";
    const userKey = await pseudonymousUserKey(id);
    localStorage.setItem(lastDomainStorageKey(userKey ?? ""), OPS);
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("test-credential"),
      fetchImpl: () => Promise.resolve(ok()()),
      maxRetries: 0,
    });
    function Probe() {
      const data = useDomainData();
      return (
        <button onClick={() => data?.remember(FINANCE)}>{data?.defaultDomainId ?? "none"}</button>
      );
    }
    render(
      <OidcAccountContext.Provider value={{ id, roles: undefined }}>
        <QueryProvider client={client}>
          <DomainProvider>
            <Probe />
          </DomainProvider>
        </QueryProvider>
      </OidcAccountContext.Provider>,
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: OPS }));
    expect(await screen.findByRole("button", { name: FINANCE })).toBeInTheDocument();
    expect({ ...localStorage }).toEqual({ [lastDomainStorageKey(userKey ?? "")]: FINANCE });
  });

  it("writes nothing to localStorage just by loading the shell", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderShell({ account: newAccount(), respond: ok() });
    await screen.findByRole("combobox", { name: "Domain" });
    expect(setItem).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
  });

  it("restores the remembered domain when it is still readable", async () => {
    const account = newAccount();
    const userKey = await pseudonymousUserKey(account.homeAccountId);
    localStorage.setItem(lastDomainStorageKey(userKey ?? ""), OPS);
    renderShell({ account, respond: ok() });
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Operations"));
  });

  it("falls back to the first readable domain when the remembered one is gone", async () => {
    const account = newAccount();
    const userKey = await pseudonymousUserKey(account.homeAccountId);
    localStorage.setItem(lastDomainStorageKey(userKey ?? ""), "commercial:t:sandbox:domain:gone");
    renderShell({ account, respond: ok() });
    const box = await screen.findByRole("combobox", { name: "Domain" });
    await waitFor(() => expect(box).toHaveTextContent("Finance"));
  });

  it("is cleared on sign-out", async () => {
    const account = newAccount();
    const userKey = await pseudonymousUserKey(account.homeAccountId);
    const key = lastDomainStorageKey(userKey ?? "");
    localStorage.setItem(key, OPS);
    const { msal } = renderShell({ account, respond: ok() });
    const config = {
      cloud: "commercial",
      tenantId: "t",
      clientId: "c",
      apiScope: "api://t/a",
    } as const;
    registerAuthClient(createMsalAuthClient(config, msal));
    const user = userEvent.setup();
    await screen.findByRole("combobox", { name: "Domain" });
    await user.click(screen.getByRole("button", { name: /^Account:/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Sign out" }));
    expect(localStorage.getItem(key)).toBeNull();
    expect(localStorage.length).toBe(0);
    expect(vi.mocked(msal.logoutRedirect)).toHaveBeenCalledTimes(1);
  });
});

describe("last selected domain is removed when the account disappears", () => {
  type Listener = (message: { eventType: string }) => void;

  /** MSAL stub whose account list can be emptied and announced, as MSAL does on sign-out. */
  function removableMsal(account: AccountInfo) {
    let accounts: AccountInfo[] = [account];
    const listeners: Listener[] = [];
    const base = createStubMsalInstance() as unknown as Record<string, unknown>;
    const msal = {
      ...base,
      getAllAccounts: () => accounts,
      getActiveAccount: () => accounts[0] ?? null,
      addEventCallback: (cb: Listener) => {
        listeners.push(cb);
        return "id";
      },
      removeEventCallback: () => undefined,
    } as unknown as IPublicClientApplication;
    return {
      msal,
      /** What MSAL does when the account is removed here or in another tab. */
      removeAccount(eventType: string) {
        accounts = [];
        act(() => {
          for (const cb of listeners) cb({ eventType });
        });
      },
    };
  }

  function mount(msal: IPublicClientApplication): void {
    const client = createApiClient({
      baseUrl: "http://api.test",
      getToken: () => Promise.resolve("test-credential"),
      fetchImpl: () => Promise.resolve(new Response(JSON.stringify({ items: LIST }))),
      maxRetries: 0,
    });
    render(
      <MsalProvider instance={msal}>
        <QueryProvider client={client}>
          <DomainProvider>
            <p>child</p>
          </DomainProvider>
        </QueryProvider>
      </MsalProvider>,
    );
  }

  it.each([
    ["sign-out in this tab", EventType.LOGOUT_SUCCESS],
    [
      "sign-out in another tab (active account changed through the shared cache)",
      EventType.ACTIVE_ACCOUNT_CHANGED,
    ],
  ])("removes the stored key after %s", async (_name, eventType) => {
    const account = newAccount();
    const userKey = await pseudonymousUserKey(account.homeAccountId);
    const key = lastDomainStorageKey(userKey ?? "");
    localStorage.setItem(key, OPS);
    const { msal, removeAccount } = removableMsal(account);
    mount(msal);
    await screen.findByText("child");
    // Let the pseudonymous key resolve so the provider knows whose key it holds.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(localStorage.getItem(key)).toBe(OPS);

    removeAccount(eventType);
    await waitFor(() => expect(localStorage.getItem(key)).toBeNull());
    expect(localStorage.length).toBe(0);
  });
});

describe("readable domain names (PRP-142)", () => {
  it("humanizeId turns the last id segment into a readable name", () => {
    expect(humanizeId(NAMELESS)).toBe("Nameless");
    expect(humanizeId(["commercial", "e2e", "sandbox", "domain", "viewer-only"].join(":"))).toBe(
      "Viewer only",
    );
    expect(humanizeId("a:b:analytics_down")).toBe("Analytics down");
    expect(humanizeId("a:b:costCenter.eu")).toBe("Cost center eu");
    expect(humanizeId("a:b:EU")).toBe("EU");
    expect(humanizeId("a:b:")).toBe("B");
    expect(humanizeId("plain")).toBe("Plain");
    expect(humanizeId("")).toBe("Unnamed");
  });

  it("domainLabel uses the catalog name, else a derived name, never the bare id", () => {
    expect(domainLabel(domainEntry(FINANCE, "Finance"))).toBe("Finance");
    expect(domainLabel(domainEntry(NAMELESS, "Nameless thing", "derived"))).toBe("Nameless");
    expect(domainLabel(domainEntry(OPS, "   "))).toBe("Ops");
    for (const entry of LIST) {
      expect(domainLabel(entry)).not.toBe(entry.domain_id);
      expect(domainLabel(entry)).not.toContain("unavailable");
      expect(domainSecondaryText(entry)).toBe(entry.domain_id);
    }
  });
});
