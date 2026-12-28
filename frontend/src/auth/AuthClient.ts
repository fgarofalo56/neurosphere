import type { AuthConfig, CloudName, OidcAuthConfig } from "./config";
import { createMsalAuthClient } from "./msal";
import { createOidcAuthClient } from "./oidcClient";

/** The signed-in person as the UI needs it. Display only: roles never grant access (C9). */
export interface AuthAccount {
  /** The issuer's identifier of the account. Never written to storage or shown as is. */
  readonly id: string;
  /** Raw `roles` claim of the ID token, untrusted; read it through `parseRoles`. */
  readonly roles: unknown;
}

/** One sign-in provider (PRP-93). A deployment has exactly one, chosen by `config.json`. */
export interface AuthClient {
  readonly kind: "entra" | "oidc";
  /** Starts the redirect to the sign-in page. */
  signIn(): Promise<void>;
  signOut(): Promise<void>;
  /** The API access token. Redirects to sign-in (and throws) when interaction is needed. */
  getToken(): Promise<string>;
  account(): AuthAccount | null;
}

/** Sign-in values of the runtime config, before a provider is chosen. */
export interface IdentitySource {
  readonly cloud: CloudName;
  readonly tenantId: string;
  readonly clientId: string;
  readonly apiScope: string;
  readonly identity?: { readonly kind: "entra" } | ({ readonly kind: "oidc" } & OidcAuthConfig);
}

/** The client the runtime config asks for. No `identity` block means Entra. */
export function createAuthClient(config: IdentitySource): AuthClient {
  if (config.identity?.kind === "oidc") return createOidcAuthClient(config.identity);
  const entra: AuthConfig = config;
  return createMsalAuthClient(entra);
}
