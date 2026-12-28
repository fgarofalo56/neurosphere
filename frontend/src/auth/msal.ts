import {
  InteractionRequiredAuthError,
  PublicClientApplication,
  type AccountInfo,
  type Configuration,
  type IPublicClientApplication,
} from "@azure/msal-browser";
import type { AuthClient } from "./AuthClient";
import { resolveAuthority } from "./authority";
import type { AuthConfig } from "./config";

export function buildMsalConfiguration(config: AuthConfig): Configuration {
  const { authority, knownAuthorities } = resolveAuthority(config.cloud, config.tenantId);
  const redirectUri =
    config.redirectUri ?? (typeof window === "undefined" ? undefined : window.location.origin);
  return {
    auth: {
      clientId: config.clientId,
      authority,
      knownAuthorities: [...knownAuthorities],
      ...(redirectUri === undefined ? {} : { redirectUri }),
    },
    // C8: sessionStorage only; no localStorage, no tokens in logs.
    // C8 governs tokens and auth state. PRP-28 separately stores ONE non-secret value in
    // localStorage: the last selected domain id, under `ns.lastDomain.<pseudonymous user key>`
    // (app/domain.tsx), cleared on sign-out. No token or other data is ever written there.
    cache: { cacheLocation: "sessionStorage" },
    system: {
      loggerOptions: {
        piiLoggingEnabled: false,
        // Swallow MSAL log output entirely so tokens can never reach console.
        loggerCallback: () => undefined,
      },
    },
  };
}

/** Creates the MSAL instance. Redirect flow is the default; no popup is used anywhere. */
export function createMsalInstance(config: AuthConfig): IPublicClientApplication {
  return new PublicClientApplication(buildMsalConfiguration(config));
}

export interface MsalAuthClient extends AuthClient {
  readonly kind: "entra";
  readonly instance: IPublicClientApplication;
}

function pickAccount(instance: IPublicClientApplication): AccountInfo | null {
  return instance.getActiveAccount() ?? instance.getAllAccounts()[0] ?? null;
}

/** Entra sign-in. Silent acquisition first; a redirect only when interaction is required. */
export function createMsalAuthClient(
  config: AuthConfig,
  instance: IPublicClientApplication = createMsalInstance(config),
): MsalAuthClient {
  const scopes = [config.apiScope];
  return {
    kind: "entra",
    instance,
    signIn: () => instance.loginRedirect({ scopes: [...scopes] }),
    async signOut() {
      const account = pickAccount(instance);
      await instance.logoutRedirect(account === null ? undefined : { account });
    },
    async getToken() {
      const account = pickAccount(instance);
      if (account === null) {
        await instance.loginRedirect({ scopes: [...scopes] });
        throw new Error("Redirecting to sign-in");
      }
      try {
        const result = await instance.acquireTokenSilent({ scopes: [...scopes], account });
        return result.accessToken;
      } catch (error) {
        if (error instanceof InteractionRequiredAuthError) {
          await instance.acquireTokenRedirect({ scopes: [...scopes], account });
          throw new Error("Redirecting to sign-in", { cause: error });
        }
        throw error;
      }
    },
    account() {
      const account = pickAccount(instance);
      return account === null
        ? null
        : { id: account.homeAccountId, roles: account.idTokenClaims?.["roles"] };
    },
  };
}
