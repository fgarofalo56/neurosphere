import {
  ErrorResponse,
  UserManager,
  WebStorageStateStore,
  type User,
  type UserManagerSettings,
} from "oidc-client-ts";
import type { AuthAccount, AuthClient } from "./AuthClient";
import type { OidcAuthConfig } from "./config";

/** Renew this many seconds before the access token expires. */
const RENEW_AHEAD_SECONDS = 30;

/** The slice of `UserManager` used here, so tests can pass a fake. */
export type OidcUserManager = Pick<
  UserManager,
  | "getUser"
  | "signinRedirect"
  | "signinRedirectCallback"
  | "signinSilent"
  | "signoutRedirect"
  | "removeUser"
>;

/**
 * - `loading`: the stored session or the sign-in response is being read.
 * - `anonymous`: nobody is signed in; the gate starts the redirect.
 * - `signed-out`: the person signed out here; signing in again needs a click.
 * - `failed`: the issuer refused or the response was unusable; no automatic retry (no loop).
 */
export type OidcStatus = "loading" | "anonymous" | "signed-in" | "signed-out" | "failed";

export interface OidcAuthClient extends AuthClient {
  readonly kind: "oidc";
  /** Finishes a sign-in redirect or restores the session. Runs once however often it is called. */
  initialize(): Promise<void>;
  status(): OidcStatus;
  subscribe(listener: () => void): () => void;
}

export function buildOidcSettings(
  config: OidcAuthConfig,
  page: Pick<Window, "location" | "sessionStorage"> = window,
): UserManagerSettings {
  // C8: session storage only, for the session AND the sign-in state (the library keeps the
  // latter, with the PKCE verifier, in localStorage unless it is told otherwise).
  const store = (): WebStorageStateStore =>
    new WebStorageStateStore({ store: page.sessionStorage });
  return {
    authority: config.authority,
    client_id: config.clientId,
    redirect_uri: `${page.location.origin}${config.redirectPath}`,
    post_logout_redirect_uri: `${page.location.origin}/`,
    response_type: "code",
    scope: config.scope,
    disablePKCE: false,
    userStore: store(),
    stateStore: store(),
    automaticSilentRenew: false,
    monitorSession: false,
    loadUserInfo: false,
  };
}

/** True when the page was opened by the issuer's answer to a sign-in request. */
export function isSignInResponse(
  location: Pick<Location, "pathname" | "search">,
  redirectPath: string,
): boolean {
  if (location.pathname !== redirectPath) return false;
  const query = new URLSearchParams(location.search);
  return query.has("state") && (query.has("code") || query.has("error"));
}

/** Where to go after sign-in: a path of this origin, or the start page. */
export function safeReturnTo(value: unknown, origin: string): string {
  if (typeof value !== "string" || !value.startsWith("/")) return "/";
  try {
    const url = new URL(value, origin);
    // A normalised path such as "/.//host" starts with "//", which a navigation reads as a host.
    if (url.origin !== origin || url.pathname.startsWith("//")) return "/";
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return "/";
  }
}

function toAccount(user: User): AuthAccount {
  return { id: `${user.profile.iss}|${user.profile.sub}`, roles: user.profile["roles"] };
}

/** Generic OIDC sign-in: authorization code flow with PKCE, full-page redirect. */
export function createOidcAuthClient(
  config: OidcAuthConfig,
  manager: OidcUserManager = new UserManager(buildOidcSettings(config)),
  location: Pick<Location, "origin" | "pathname" | "search" | "hash" | "replace"> = window.location,
): OidcAuthClient {
  let status: OidcStatus = "loading";
  let account: AuthAccount | null = null;
  let started: Promise<void> | null = null;
  let renewal: Promise<User | null> | null = null;
  const listeners = new Set<() => void>();

  function update(next: OidcStatus, user: User | null = null): void {
    status = next;
    account = user === null ? null : toAccount(user);
    for (const listener of listeners) listener();
  }

  async function start(): Promise<void> {
    try {
      if (isSignInResponse(location, config.redirectPath)) {
        const user = await manager.signinRedirectCallback();
        // A real navigation: the router must start on the page the person asked for, and the
        // code must leave the address bar and the history.
        location.replace(safeReturnTo(user.state, location.origin));
        return;
      }
      const user = await manager.getUser();
      if (user === null) update("anonymous");
      else update("signed-in", user);
    } catch {
      // The cause may hold parts of the response, so it is neither shown nor logged.
      update("failed");
    }
  }

  async function signIn(): Promise<void> {
    const here = isSignInResponse(location, config.redirectPath)
      ? "/"
      : `${location.pathname}${location.search}${location.hash}`;
    try {
      await manager.signinRedirect({ state: here });
    } catch {
      update("failed");
    }
  }

  async function redirectToSignIn(): Promise<never> {
    await signIn();
    throw new Error("Redirecting to sign-in");
  }

  async function renew(): Promise<User | null> {
    try {
      return await manager.signinSilent();
    } catch (error) {
      // The issuer no longer accepts the refresh token. Anything else (network) is rethrown.
      if (error instanceof ErrorResponse) return null;
      throw error;
    }
  }

  return {
    kind: "oidc",
    status: () => status,
    account: () => account,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    initialize: () => (started ??= start()),
    signIn,
    async getToken() {
      const user = await manager.getUser();
      if (user === null) return redirectToSignIn();
      const remaining = user.expires_in;
      if (remaining === undefined || remaining > RENEW_AHEAD_SECONDS) return user.access_token;
      if (user.refresh_token !== undefined) {
        // Parallel requests share one renewal: issuers rotate refresh tokens.
        renewal ??= renew().finally(() => {
          renewal = null;
        });
        const renewed = await renewal;
        if (renewed !== null) return renewed.access_token;
      }
      return redirectToSignIn();
    },
    async signOut() {
      update("signed-out");
      try {
        await manager.signoutRedirect();
      } catch {
        // No end-session endpoint in the metadata: the local session still ends.
        await manager.removeUser();
      }
    },
  };
}
