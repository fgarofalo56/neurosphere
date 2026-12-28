/**
 * Auth configuration shape. Defined locally so `auth/` has no dependency on
 * `app/` (owned by another lane); the integrator wires the runtime
 * `config.json` values (C7) into this type.
 */
export type CloudName = "commercial" | "government";

export interface AuthConfig {
  readonly cloud: CloudName;
  readonly tenantId: string;
  readonly clientId: string;
  /** API scope from runtime config; never hard-coded (audiences differ per cloud). */
  readonly apiScope: string;
  /** Must match the registered SPA redirect URI exactly. Defaults to window origin. */
  readonly redirectUri?: string | undefined;
}

/** Generic OIDC sign-in (PRP-93): authorization code with PKCE against `authority`. */
export interface OidcAuthConfig {
  /** Issuer URL; the browser reads `<authority>/.well-known/openid-configuration`. */
  readonly authority: string;
  readonly clientId: string;
  /** Space-separated scopes, always with `openid`. */
  readonly scope: string;
  /** Path of this app registered as redirect URI, for example `/`. */
  readonly redirectPath: string;
}
