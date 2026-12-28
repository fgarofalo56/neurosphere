// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorResponse, UserManager, type User } from "oidc-client-ts";
import type { OidcAuthConfig } from "./config";
import {
  buildOidcSettings,
  createOidcAuthClient,
  isSignInResponse,
  safeReturnTo,
  type OidcUserManager,
} from "./oidcClient";

const config: OidcAuthConfig = {
  authority: "https://idp.example.test/realms/ns",
  clientId: "ns-web",
  scope: "openid profile",
  redirectPath: "/",
};
const ORIGIN = "https://app.example.test";

function user(overrides: Partial<User> = {}): User {
  return {
    access_token: "access-1",
    expires_in: 300,
    profile: { iss: config.authority, sub: "s1", aud: "ns-web", exp: 0, iat: 0, roles: ["Admin"] },
    ...overrides,
  } as User;
}

function manager(stored: User | null) {
  return {
    getUser: vi.fn(() => Promise.resolve(stored)),
    signinRedirect: vi.fn(() => Promise.resolve()),
    signinRedirectCallback: vi.fn(() => Promise.resolve(user({ state: "/catalog?q=1" }))),
    signinSilent: vi.fn(() => Promise.resolve<User | null>(user({ access_token: "access-2" }))),
    signoutRedirect: vi.fn(() => Promise.resolve()),
    removeUser: vi.fn(() => Promise.resolve()),
  } satisfies OidcUserManager;
}

function page(path = "/catalog", search = "") {
  return { origin: ORIGIN, pathname: path, search, hash: "", replace: vi.fn() };
}

function errorResponse(): ErrorResponse {
  return new ErrorResponse({ error: "invalid_grant" });
}

describe("OIDC settings", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("asks for an authorization code with PKCE and no iframe or background session", () => {
    expect(buildOidcSettings(config)).toMatchObject({
      authority: config.authority,
      client_id: "ns-web",
      response_type: "code",
      disablePKCE: false,
      automaticSilentRenew: false,
      monitorSession: false,
      redirect_uri: `${window.location.origin}/`,
    });
  });

  it("keeps the session and the PKCE state out of localStorage", async () => {
    const settings = buildOidcSettings(config);
    await settings.userStore?.set("user", "token-value");
    await settings.stateStore?.set("state", "verifier-value");
    expect(window.localStorage).toHaveLength(0);
    expect(window.sessionStorage).toHaveLength(2);
    // The library must take both stores as given.
    const real = new UserManager(settings).settings;
    expect(real.userStore).toBe(settings.userStore);
    expect(real.stateStore).toBe(settings.stateStore);
  });
});

describe("sign-in response", () => {
  it("is recognised only on the redirect path with state and code or error", () => {
    expect(isSignInResponse({ pathname: "/", search: "?code=a&state=b" }, "/")).toBe(true);
    expect(isSignInResponse({ pathname: "/", search: "?error=x&state=b" }, "/")).toBe(true);
    expect(isSignInResponse({ pathname: "/", search: "?code=a" }, "/")).toBe(false);
    expect(isSignInResponse({ pathname: "/map", search: "?code=a&state=b" }, "/")).toBe(false);
  });

  it("returns to a path of this origin only", () => {
    expect(safeReturnTo("/map?x=1#y", ORIGIN)).toBe("/map?x=1#y");
    for (const bad of [
      "//evil.example/",
      "/\\evil.example",
      "/.//evil.example/x",
      "/%2e//evil.example",
      "https://evil.example/",
      7,
      undefined,
    ]) {
      expect(safeReturnTo(bad, ORIGIN)).toBe("/");
    }
  });

  it("finishes the redirect once and then opens the requested page", async () => {
    const m = manager(null);
    const location = page("/", "?code=a&state=b");
    const client = createOidcAuthClient(config, m, location);
    await Promise.all([client.initialize(), client.initialize()]);
    expect(m.signinRedirectCallback).toHaveBeenCalledTimes(1);
    expect(location.replace).toHaveBeenCalledWith("/catalog?q=1");
  });

  it("stops at a refusal instead of redirecting again", async () => {
    const m = manager(null);
    m.signinRedirectCallback.mockRejectedValue(errorResponse());
    const client = createOidcAuthClient(config, m, page("/", "?error=access_denied&state=b"));
    await client.initialize();
    expect(client.status()).toBe("failed");
    expect(m.signinRedirect).not.toHaveBeenCalled();
  });
});

describe("OIDC client", () => {
  it("restores a stored session and exposes the account", async () => {
    const client = createOidcAuthClient(config, manager(user()), page());
    const seen = vi.fn();
    client.subscribe(seen);
    await client.initialize();
    expect(client.status()).toBe("signed-in");
    expect(client.account()).toEqual({ id: `${config.authority}|s1`, roles: ["Admin"] });
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it("is anonymous without a session and remembers the page when signing in", async () => {
    const m = manager(null);
    const client = createOidcAuthClient(config, m, page("/map", "?a=1"));
    await client.initialize();
    expect(client.status()).toBe("anonymous");
    expect(client.account()).toBeNull();
    await client.signIn();
    expect(m.signinRedirect).toHaveBeenCalledWith({ state: "/map?a=1" });
  });

  it("returns a fresh token without renewing", async () => {
    const m = manager(user());
    await expect(createOidcAuthClient(config, m, page()).getToken()).resolves.toBe("access-1");
    expect(m.signinSilent).not.toHaveBeenCalled();
  });

  it("renews an expiring token once for parallel requests", async () => {
    const m = manager(user({ expires_in: 5, refresh_token: "r" }));
    const client = createOidcAuthClient(config, m, page());
    await expect(Promise.all([client.getToken(), client.getToken()])).resolves.toEqual([
      "access-2",
      "access-2",
    ]);
    expect(m.signinSilent).toHaveBeenCalledTimes(1);
  });

  it("redirects when nobody is signed in or the token cannot be renewed", async () => {
    const refused = manager(user({ expires_in: 5, refresh_token: "r" }));
    refused.signinSilent.mockRejectedValue(errorResponse());
    for (const m of [manager(null), manager(user({ expires_in: 5 })), refused]) {
      const client = createOidcAuthClient(config, m, page());
      await expect(client.getToken()).rejects.toThrow("Redirecting to sign-in");
      expect(m.signinRedirect).toHaveBeenCalledTimes(1);
    }
  });

  it("does not sign the person out over a network failure", async () => {
    const m = manager(user({ expires_in: 5, refresh_token: "r" }));
    m.signinSilent.mockRejectedValue(new TypeError("network"));
    await expect(createOidcAuthClient(config, m, page()).getToken()).rejects.toThrow("network");
    expect(m.signinRedirect).not.toHaveBeenCalled();
  });

  it("ends the local session when the issuer has no end-session endpoint", async () => {
    const m = manager(user());
    m.signoutRedirect.mockRejectedValue(new Error("No end session endpoint"));
    const client = createOidcAuthClient(config, m, page());
    await client.initialize();
    await client.signOut();
    expect(m.removeUser).toHaveBeenCalledTimes(1);
    expect(client.status()).toBe("signed-out");
    expect(client.account()).toBeNull();
  });
});
